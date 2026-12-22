# Linux Ops Toolkit — Ansible, Python, Docker

Built as a take-home assignment for a DevOps Engineer role; now maintained as a reference implementation.

Ansible playbook for open file limits, a Python GeoIP-to-SQLite collector, its Docker image, and written answers on infrastructure design and Linux troubleshooting.

## Environment

- Target OS: Ubuntu Server 22.04 LTS x64
- Developed and tested on Ubuntu (WSL2)
- Tools used for testing: ansible-core 2.16, ansible-lint 6.17, Python 3.12, pylint 4.1, pytest 9.2, Docker Engine 29.1

## Repository layout

| Task | Branch | Location | Status |
|------|--------|----------|--------|
| 1. Ansible – "Too many open files" limit | `task-1-ansible-nofile-limit` | `task-1-ansible/` | done |
| 2. GeoIP → SQLite Python script | `task-2-geoip-sqlite` | `task-2-geoip/` | done |
| 3. Docker image for the script | `task-3-docker-image` | `task-3-docker/` (pointer) → `task-2-geoip/Dockerfile` | done |
| 4. Infrastructure vision | `task-4-infra-vision` | `docs/task-4-infrastructure-vision.md` | done |
| 5. Server down troubleshooting | `task-5-server-down` | `docs/task-5-server-down-troubleshooting.md` | done |
| 6. (Bonus) CPU cores troubleshooting | `task-6-cpu-cores` | `docs/task-6-cpu-cores-troubleshooting.md` | done |

## Workflow

Each task is developed on its own branch and merged into `master` through a pull request with a merge commit (PR #1–#6), so the branch history is visible in `git log --graph`.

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

Multi-stage Docker image for the Task 2 script based on `python:3.12-alpine`, running as a non-root user. The SQLite database lives on the host via a bind mount, so data survives container recreation. Image size is 79 MB on disk and 19.2 MB compressed. Run details, `--user` rationale and health check are in [task-2-geoip/README.md](task-2-geoip/README.md#docker-task-3).

```bash
cd task-2-geoip
docker build -t geoip-collector .
mkdir -p data
docker run -d --name geoip -v "$(pwd)/data:/data" --user "$(id -u):$(id -g)" geoip-collector
```

## Task 4

Infrastructure vision for monitoring, provisioning, de-provisioning, backup, hypervisor and log collecting across a bare-metal Java tier and a virtualized supporting tier: [docs/task-4-infrastructure-vision.md](docs/task-4-infrastructure-vision.md).

## Task 5

Step-by-step troubleshooting of a remote server that is unreachable over the public network but alive on the private one, with an elaborate two-fault failure scenario: [docs/task-5-server-down-troubleshooting.md](docs/task-5-server-down-troubleshooting.md).

## Task 6 (bonus)

Troubleshooting a server where a few cores run at 100 % while the rest idle and the load is not from userland, from per-core classification to NIC queue and kernel fixes: [docs/task-6-cpu-cores-troubleshooting.md](docs/task-6-cpu-cores-troubleshooting.md).
