# Task 2 – GeoIP to SQLite collector

`geoip_collector.py` resolves the host's public IP, fetches GeoIP data for it from
`http://www.geoplugin.net/json.gp?ip=<ip>` and stores the full response in SQLite.
It runs in a loop, once per minute by default, until it receives SIGTERM or SIGINT.

Dependencies: Python 3.12, `requests`.

## Note on the geoplugin.net API

geoplugin.net now returns HTTP 403 for all requests; the service moved to a paid plan
(see geoplugin.com). Verified with `curl` on 2026-11-25. The script keeps geoplugin as
the primary endpoint, as required by the task, and falls back to `ip-api.com`, which
returns the same kind of data (free for non-commercial use, 45 requests/min; this script
makes 1/min). Both endpoints are configurable via environment variables. Because the
schema is dynamic, a different provider's field names are stored without code changes.
Each row records which provider answered in the `provider` column.

## Database schema

Table `geoip_records`:

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | Row id |
| `fetched_at` | TEXT NOT NULL | UTC timestamp, ISO 8601 |
| `public_ip` | TEXT NOT NULL | IP the lookup was made for |
| `provider` | TEXT NOT NULL | Hostname of the API that answered (e.g. `ip-api.com`) |
| `raw_json` | TEXT NOT NULL | Full API response as JSON |
| `<api_key>` | TEXT | One column per key returned by the API (e.g. `geoplugin_city`, `country`) |

Columns for API keys are created on demand. On every insert the script compares the
response keys with `PRAGMA table_info` and runs `ALTER TABLE ... ADD COLUMN` for any
key not yet present. Key names are sanitized to `[A-Za-z0-9_]` and validated before
being used in DDL. Values are stored as text; `null` stays `NULL`.

Why dynamic columns plus `raw_json`: the assignment requires storing every field the
API returns, and the API does not publish a fixed schema. Dynamic columns keep the data
queryable with plain SQL, while `raw_json` guarantees nothing is lost if the API changes
shape or returns nested values.

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `GEOIP_DB_PATH` | `data/geoip.db` | SQLite file; parent directory is created if missing |
| `GEOIP_INTERVAL_SECONDS` | `60` | Seconds between fetches (measured start to start) |
| `GEOIP_HTTP_TIMEOUT` | `10` | HTTP timeout in seconds |
| `GEOIP_PUBLIC_IP_URL` | `https://api.ipify.org?format=json` | Public IP lookup endpoint |
| `GEOIP_API_URL` | `http://www.geoplugin.net/json.gp?ip={ip}` | Primary GeoIP endpoint template; `{ip}` is replaced |
| `GEOIP_FALLBACK_API_URL` | `http://ip-api.com/json/{ip}` | Fallback endpoint template. Empty string disables the fallback |
| `GEOIP_PUBLIC_IP` | unset | If set, skip the public IP lookup and use this address |
| `GEOIP_RUN_ONCE` | unset | If `1`, do a single iteration and exit |

The public IP is resolved via ipify because geoplugin requires an explicit IP and a host
behind NAT does not know its own public address.

## Run

```bash
cd task-2-geoip
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python geoip_collector.py
```

Logs go to stdout. Stop with Ctrl+C or SIGTERM; the current iteration finishes and the
database connection is closed.

Single iteration:

```bash
GEOIP_RUN_ONCE=1 python geoip_collector.py
```

## Verify

```bash
sqlite3 data/geoip.db \
  "SELECT id, fetched_at, public_ip, provider, country, city, isp, query
   FROM geoip_records ORDER BY id DESC LIMIT 5;"
```

Columns such as `country`, `city`, `isp` and `query` come from ip-api.com; records from
geoplugin.net fill `geoplugin_*` columns instead. Rows from a provider that does not
return a given field have `NULL` in that column.

```bash
sqlite3 data/geoip.db "SELECT provider, COUNT(*) FROM geoip_records GROUP BY provider;"
```

Schema:

```bash
sqlite3 data/geoip.db ".schema geoip_records"
```

## Lint and tests

```bash
pip install -r requirements-dev.txt
pylint geoip_collector.py tests/
pytest -q
```

Tests use an in-memory database and mocked HTTP; no network access is needed.
