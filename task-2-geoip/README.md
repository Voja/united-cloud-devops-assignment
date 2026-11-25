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

## Docker (Task 3)

Build:

```bash
cd task-2-geoip
docker build -t geoip-collector .
```

Run with the database on the host:

```bash
mkdir -p data
docker run -d --name geoip \
  -v "$(pwd)/data:/data" \
  --user "$(id -u):$(id -g)" \
  geoip-collector
```

Why `--user`: the image runs as a non-root user (uid 10001). A bind-mounted directory
keeps the host owner, so without `--user` the container cannot write to `/data` and the
script fails with `Permission denied`. Passing the host uid:gid makes the files on the host
owned by you. The alternative is a named volume, where the `chown` done in the image
applies and `--user` is not needed:

```bash
docker run -d --name geoip -v geoip-data:/data geoip-collector
```

Logs:

```bash
docker logs -f geoip
```

Check the database on the host:

```bash
sqlite3 data/geoip.db "SELECT fetched_at, provider, country, city FROM geoip_records ORDER BY id DESC LIMIT 5;"
# or without the sqlite3 CLI:
python3 -c "import sqlite3; print(sqlite3.connect('data/geoip.db').execute('SELECT COUNT(*), MAX(fetched_at) FROM geoip_records').fetchone())"
```

Stop:

```bash
docker stop geoip
```

`docker stop` sends SIGTERM. The script handles it and exits immediately, so the container
stops cleanly without waiting for the 10 s kill timeout.

Override configuration with `-e`:

```bash
docker run -d --name geoip -v "$(pwd)/data:/data" --user "$(id -u):$(id -g)" \
  -e GEOIP_INTERVAL_SECONDS=30 geoip-collector
```

Health check: the container is `healthy` while `/data/geoip.db` exists and was modified
within the last 180 s (three missed intervals mark it `unhealthy`). See `docker ps` or
`docker inspect --format '{{.State.Health.Status}}' geoip`.

## Image size

`docker images geoip-collector` (Docker Engine 29.1, image ID `1c9fc734cb0f`):

| Metric | Size |
|--------|------|
| On disk (uncompressed) | 79 MB |
| Content size (compressed layers) | 19.2 MB |

Verified:

- The container creates `data/geoip.db` on the host via the bind mount and writes a record every minute.
- HEALTHCHECK reports `healthy` after the start period.
- `docker stop` completes in under 1 s because the script handles SIGTERM.

`python:3.12` is about 1 GB and `python:3.12-slim` about 130 MB. `python:3.12-alpine` is
about 50 MB, and the multi-stage build adds only `requests` and its dependencies plus the
script, leaving pip's cache and build files in the discarded builder stage.
