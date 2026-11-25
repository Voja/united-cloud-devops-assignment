"""Collect GeoIP information for the current public IP into SQLite.

Every GEOIP_INTERVAL_SECONDS the script resolves the host's public IP,
queries a GeoIP API and stores the full response in a SQLite database.
The primary endpoint is geoplugin.net, as required by the task; if it fails
an optional fallback endpoint is tried. The table schema grows dynamically:
each key returned by the API gets its own TEXT column, and the raw JSON is
kept alongside.
"""

import json
import logging
import os
import re
import signal
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Optional
from urllib.parse import urlparse

import requests

DB_PATH = os.environ.get("GEOIP_DB_PATH", "data/geoip.db")
INTERVAL_SECONDS = int(os.environ.get("GEOIP_INTERVAL_SECONDS", "60"))
HTTP_TIMEOUT = int(os.environ.get("GEOIP_HTTP_TIMEOUT", "10"))
PUBLIC_IP_URL = os.environ.get("GEOIP_PUBLIC_IP_URL", "https://api.ipify.org?format=json")
GEOIP_API_URL = os.environ.get("GEOIP_API_URL", "http://www.geoplugin.net/json.gp?ip={ip}")
GEOIP_FALLBACK_API_URL = os.environ.get("GEOIP_FALLBACK_API_URL", "http://ip-api.com/json/{ip}")

TABLE_NAME = "geoip_records"
FIXED_COLUMNS = ("id", "fetched_at", "public_ip", "provider", "raw_json")
COLUMN_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

LOGGER = logging.getLogger("geoip_collector")


def get_public_ip(session: requests.Session) -> str:
    """Return the current public IP address.

    If GEOIP_PUBLIC_IP is set in the environment it is returned directly,
    otherwise the address is looked up via PUBLIC_IP_URL.
    """
    override = os.environ.get("GEOIP_PUBLIC_IP")
    if override:
        return override
    response = session.get(PUBLIC_IP_URL, timeout=HTTP_TIMEOUT)
    response.raise_for_status()
    return str(response.json()["ip"])


def fetch_geoip(session: requests.Session, url_template: str, ip: str) -> Dict[str, Any]:
    """Fetch GeoIP data for ``ip`` from ``url_template`` (with an ``{ip}`` placeholder)."""
    response = session.get(url_template.format(ip=ip), timeout=HTTP_TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError(f"Unexpected GeoIP response type: {type(payload).__name__}")
    return payload


def provider_name(url_template: str) -> str:
    """Return the hostname of an API URL template, used as the ``provider`` value."""
    return urlparse(url_template).hostname or url_template


def sanitize_column_name(key: str) -> str:
    """Convert an API key into a safe SQLite column name.

    Anything outside [A-Za-z0-9_] becomes "_". A leading digit gets a "_" prefix.
    """
    name = re.sub(r"[^A-Za-z0-9_]", "_", key)
    if not name or name[0].isdigit():
        name = f"_{name}"
    return name


def ensure_table(conn: sqlite3.Connection) -> None:
    """Create the records table with its fixed columns if it does not exist."""
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fetched_at TEXT NOT NULL,
            public_ip TEXT NOT NULL,
            provider TEXT NOT NULL,
            raw_json TEXT NOT NULL
        )
        """
    )
    conn.commit()


def existing_columns(conn: sqlite3.Connection) -> set:
    """Return the set of column names currently present in the records table."""
    rows = conn.execute(f"PRAGMA table_info({TABLE_NAME})").fetchall()
    return {row[1] for row in rows}


def ensure_columns(conn: sqlite3.Connection, keys: Iterable[str]) -> Dict[str, str]:
    """Add a TEXT column for every API key that is not yet in the table.

    Returns a mapping of original key -> column name.
    """
    present = existing_columns(conn)
    mapping: Dict[str, str] = {}
    for key in keys:
        column = sanitize_column_name(key)
        if not COLUMN_NAME_RE.match(column):
            raise ValueError(f"Refusing unsafe column name derived from key {key!r}")
        mapping[key] = column
        if column in present:
            continue
        # Quoted so that keys which are SQL keywords (e.g. ip-api.com's "as") work.
        conn.execute(f'ALTER TABLE {TABLE_NAME} ADD COLUMN "{column}" TEXT')
        present.add(column)
        LOGGER.info("Added column %s", column)
    conn.commit()
    return mapping


def to_text(value: Any) -> Optional[str]:
    """Convert an API value to str for storage, keeping None as NULL."""
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def store_record(
    conn: sqlite3.Connection,
    fetched_at: str,
    ip: str,
    provider: str,
    payload: Dict[str, Any],
) -> None:
    """Insert one GeoIP record, adding columns for any new keys first."""
    mapping = ensure_columns(conn, payload.keys())
    columns = ["fetched_at", "public_ip", "provider", "raw_json"]
    values: list = [fetched_at, ip, provider, json.dumps(payload, ensure_ascii=False)]
    for key, column in mapping.items():
        if column in FIXED_COLUMNS:
            continue
        columns.append(column)
        values.append(to_text(payload[key]))
    column_list = ", ".join(f'"{column}"' for column in columns)
    placeholders = ", ".join("?" for _ in values)
    conn.execute(f"INSERT INTO {TABLE_NAME} ({column_list}) VALUES ({placeholders})", values)
    conn.commit()


def fetch_with_fallback(session: requests.Session, ip: str) -> Optional[tuple]:
    """Try the primary API, then the fallback. Returns (provider, payload) or None."""
    templates = [GEOIP_API_URL]
    if GEOIP_FALLBACK_API_URL:
        templates.append(GEOIP_FALLBACK_API_URL)
    for template in templates:
        provider = provider_name(template)
        try:
            return provider, fetch_geoip(session, template, ip)
        except (requests.RequestException, ValueError) as exc:
            LOGGER.warning("Provider %s failed: %s", provider, exc)
    return None


def run_once(session: requests.Session, conn: sqlite3.Connection) -> bool:
    """Perform one collect-and-store iteration. Returns True on success."""
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        ip = get_public_ip(session)
    except (requests.RequestException, ValueError, KeyError) as exc:
        LOGGER.error("Public IP lookup failed: %s", exc)
        return False
    result = fetch_with_fallback(session, ip)
    if result is None:
        LOGGER.error("All GeoIP providers failed for %s", ip)
        return False
    provider, payload = result
    try:
        store_record(conn, fetched_at, ip, provider, payload)
    except sqlite3.Error as exc:
        LOGGER.error("Database error: %s", exc)
        return False
    LOGGER.info("Stored record from %s for %s (%d fields)", provider, ip, len(payload))
    return True


def install_signal_handlers(stop_event: threading.Event) -> None:
    """Make SIGTERM and SIGINT set ``stop_event`` so the loop exits cleanly."""

    def handler(signum: int, _frame: Any) -> None:
        LOGGER.info("Received signal %d, shutting down", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)


def main() -> None:
    """Entry point: set up logging, signals and the database, then run the loop."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    stop_event = threading.Event()
    install_signal_handlers(stop_event)

    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    run_once_only = os.environ.get("GEOIP_RUN_ONCE") == "1"
    LOGGER.info("Using database %s, interval %ds", DB_PATH, INTERVAL_SECONDS)

    conn = sqlite3.connect(DB_PATH)
    session = requests.Session()
    try:
        ensure_table(conn)
        while not stop_event.is_set():
            started = time.monotonic()
            run_once(session, conn)
            if run_once_only:
                break
            elapsed = time.monotonic() - started
            # Sleep only for what is left of the interval; wakes early on stop.
            stop_event.wait(max(0.0, INTERVAL_SECONDS - elapsed))
    finally:
        session.close()
        conn.close()
        LOGGER.info("Stopped")


if __name__ == "__main__":
    main()
