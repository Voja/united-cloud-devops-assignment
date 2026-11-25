# United Cloud – DevOps Engineer Assignment

Solutions for the United Cloud DevOps Engineer assignment: Ansible, Python, Docker and infrastructure troubleshooting tasks.

## Environment

- Target OS: Ubuntu Server 22.04 LTS x64
- Developed and tested on Ubuntu (WSL2)

## Repository layout

| Task | Branch | Location | Status |
|------|--------|----------|--------|
| 1. Ansible – "Too many open files" limit | `task-1-ansible-nofile-limit` | `task-1-ansible/` | done |
| 2. GeoIP → SQLite Python script | `task-2-geoip-sqlite` | `task-2-geoip/` | done |
| 3. Docker image for the script | `task-3-docker-image` | `task-2-geoip/Dockerfile` | pending |
| 4. Infrastructure vision | `task-4-infra-vision` | `docs/task-4-infrastructure-vision.md` | pending |
| 5. Server down troubleshooting | `task-5-server-down` | `docs/task-5-server-down-troubleshooting.md` | pending |
| 6. (Bonus) CPU cores troubleshooting | `task-6-cpu-cores` | `docs/task-6-cpu-cores-troubleshooting.md` | pending |

## Workflow

Each task is developed on its own branch and merged into `master` with a merge commit.

## Task 1

Ansible playbook that raises the open file descriptor limit on three layers: kernel (`fs.file-max`), PAM (`limits.d`) and systemd (`DefaultLimitNOFILE`, optional per-service `LimitNOFILE`). Details, variables and verification steps are in [task-1-ansible/README.md](task-1-ansible/README.md).

```bash
cd task-1-ansible
ansible-playbook playbook.yml -K
```

## Task 2

Python script that resolves the host's public IP, fetches GeoIP data for it and stores every field the API returns in SQLite, each record with a UTC timestamp, once per minute. The schema is dynamic: each API key becomes a TEXT column and the raw JSON is kept alongside. geoplugin.net now returns HTTP 403 (paid plan), so the script keeps it as the primary endpoint and falls back to ip-api.com. Details, schema and configuration are in [task-2-geoip/README.md](task-2-geoip/README.md).

```bash
cd task-2-geoip
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python geoip_collector.py
```

Checks:

```bash
pip install -r requirements-dev.txt
pylint geoip_collector.py tests/   # 10.00/10
pytest -q                          # 7 passed
```

## Task 3
