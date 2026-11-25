"""Offline unit tests for geoip_collector."""

import json
import sqlite3
from unittest import mock

import pytest
import requests

import geoip_collector as gc


@pytest.fixture(name="conn")
def conn_fixture():
    """In-memory SQLite connection with the records table created."""
    connection = sqlite3.connect(":memory:")
    gc.ensure_table(connection)
    yield connection
    connection.close()


def fake_response(payload):
    """Build a mock requests.Response returning ``payload`` from .json()."""
    response = mock.Mock()
    response.json.return_value = payload
    response.raise_for_status.return_value = None
    return response


def test_ensure_columns_adds_and_sanitizes(conn):
    """New keys get TEXT columns; unsafe characters are replaced with underscores."""
    mapping = gc.ensure_columns(conn, ["geoplugin_city", "geoplugin-region", "2nd key"])

    assert mapping == {
        "geoplugin_city": "geoplugin_city",
        "geoplugin-region": "geoplugin_region",
        "2nd key": "_2nd_key",
    }
    columns = gc.existing_columns(conn)
    assert {"geoplugin_city", "geoplugin_region", "_2nd_key"} <= columns


def test_ensure_columns_accepts_sql_keyword_keys(conn):
    """Keys that are SQL keywords (ip-api.com returns "as") are stored and readable."""
    gc.store_record(conn, "2026-01-01T00:00:00+00:00", "1.2.3.4", "ip-api.com", {"as": "AS1"})

    assert conn.execute(f'SELECT "as" FROM {gc.TABLE_NAME}').fetchone()[0] == "AS1"


def test_ensure_columns_is_idempotent(conn):
    """Calling ensure_columns twice with the same keys does not fail or duplicate."""
    gc.ensure_columns(conn, ["geoplugin_city"])
    gc.ensure_columns(conn, ["geoplugin_city"])

    rows = conn.execute(f"PRAGMA table_info({gc.TABLE_NAME})").fetchall()
    assert [row[1] for row in rows].count("geoplugin_city") == 1


def test_store_record_writes_all_keys_and_raw_json(conn):
    """Every payload key is stored as text, provider and raw JSON are preserved."""
    payload = {
        "geoplugin_request": "1.2.3.4",
        "geoplugin_city": "Belgrade",
        "geoplugin_latitude": 44.8,
        "geoplugin_timezone": None,
    }
    gc.store_record(conn, "2026-01-01T00:00:00+00:00", "1.2.3.4", "www.geoplugin.net", payload)

    conn.row_factory = sqlite3.Row
    row = conn.execute(f"SELECT * FROM {gc.TABLE_NAME}").fetchone()
    assert row["fetched_at"] == "2026-01-01T00:00:00+00:00"
    assert row["public_ip"] == "1.2.3.4"
    assert row["provider"] == "www.geoplugin.net"
    assert row["geoplugin_request"] == "1.2.3.4"
    assert row["geoplugin_city"] == "Belgrade"
    assert row["geoplugin_latitude"] == "44.8"
    assert row["geoplugin_timezone"] is None
    assert json.loads(row["raw_json"]) == payload


def test_run_once_returns_false_when_all_providers_fail(conn, monkeypatch):
    """Network failures on both providers are logged and reported as False, not raised."""
    monkeypatch.setenv("GEOIP_PUBLIC_IP", "1.2.3.4")
    session = mock.Mock(spec=requests.Session)
    session.get.side_effect = requests.ConnectionError("boom")

    assert gc.run_once(session, conn) is False
    assert session.get.call_count == 2
    assert conn.execute(f"SELECT COUNT(*) FROM {gc.TABLE_NAME}").fetchone()[0] == 0


def test_run_once_uses_fallback_when_primary_fails(conn, monkeypatch):
    """Primary provider raises; fallback response is stored with its hostname as provider."""
    monkeypatch.setenv("GEOIP_PUBLIC_IP", "1.2.3.4")
    fallback_payload = {"status": "success", "country": "Serbia", "query": "1.2.3.4"}
    session = mock.Mock(spec=requests.Session)
    session.get.side_effect = [
        requests.HTTPError("403 Forbidden"),
        fake_response(fallback_payload),
    ]

    assert gc.run_once(session, conn) is True

    urls = [call.args[0] for call in session.get.call_args_list]
    assert urls == ["http://www.geoplugin.net/json.gp?ip=1.2.3.4", "http://ip-api.com/json/1.2.3.4"]

    conn.row_factory = sqlite3.Row
    row = conn.execute(f"SELECT * FROM {gc.TABLE_NAME}").fetchone()
    assert row["provider"] == "ip-api.com"
    assert row["country"] == "Serbia"
    assert row["query"] == "1.2.3.4"
    assert json.loads(row["raw_json"]) == fallback_payload


def test_get_public_ip_uses_env_override(monkeypatch):
    """GEOIP_PUBLIC_IP short-circuits the HTTP lookup."""
    monkeypatch.setenv("GEOIP_PUBLIC_IP", "203.0.113.7")
    session = mock.Mock(spec=requests.Session)

    assert gc.get_public_ip(session) == "203.0.113.7"
    session.get.assert_not_called()
