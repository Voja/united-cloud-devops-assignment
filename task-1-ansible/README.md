# Task 1 – Ansible: "Too many open files"

Playbook that raises the open file descriptor (`nofile`) limit on Ubuntu Server 22.04. Uses only `ansible.builtin` modules.

## Why three layers

A process hits "Too many open files" when it reaches its per-process `RLIMIT_NOFILE`, or when the kernel runs out of file handles globally. The effective limit depends on how the process was started, so one setting is not enough:

| Layer | File | Applies to |
|-------|------|------------|
| Kernel | `/etc/sysctl.d/99-nofile.conf` (`fs.file-max`) | All processes, system-wide ceiling |
| PAM | `/etc/security/limits.d/99-nofile.conf` | Login sessions (SSH, su, cron with PAM) via `pam_limits` |
| systemd | `/etc/systemd/system.conf.d/99-nofile.conf` (`DefaultLimitNOFILE`) and optional `<service>.service.d/99-nofile.conf` (`LimitNOFILE`) | Services started by systemd |

systemd services do not go through PAM, so `limits.conf` has no effect on them. A service such as nginx or a database keeps its old limit no matter what `limits.conf` says. For services the limit must be set in systemd: globally with `DefaultLimitNOFILE`, or per unit with `LimitNOFILE` in a drop-in.

## Variables

Defined in `group_vars/all.yml`:

| Variable | Default | Description |
|----------|---------|-------------|
| `nofile_soft_limit` | `65536` | Soft nofile limit (PAM and systemd) |
| `nofile_hard_limit` | `65536` | Hard nofile limit (PAM and systemd) |
| `fs_file_max` | `2097152` | Kernel `fs.file-max` |
| `service_name` | `""` | Service to get a per-unit `LimitNOFILE` drop-in. Empty = skip |
| `service_restart` | `false` | Restart `service_name` after writing its drop-in |

Override on the command line:

```bash
ansible-playbook playbook.yml -K -e service_name=nginx -e service_restart=true
```

## Run

```bash
cd task-1-ansible
ansible-playbook playbook.yml -K            # apply
ansible-playbook playbook.yml -K --check --diff   # dry run, show changes
```

The inventory targets `localhost` with a local connection. Replace `inventory.ini` with real hosts for remote use.

## Verify

Kernel and systemd defaults:

```bash
sysctl -n fs.file-max
systemctl show --property=DefaultLimitNOFILE
```

A running service (after restart):

```bash
cat /proc/$(systemctl show -p MainPID --value nginx)/limits | grep 'open files'
```

A login session:

```bash
ulimit -n     # run in a NEW login session (new SSH connection or su - user)
```

## Notes

- PAM limits apply only to sessions started after the change. Existing shells keep the old value.
- `DefaultLimitNOFILE` applies to services started after `daemon-reload`. Per-service `LimitNOFILE` takes effect only after that service is restarted.
- The runtime `sysctl -w fs.file-max` step is allowed to fail because some environments (WSL, containers) do not permit writing it. The file in `/etc/sysctl.d/` is still written and applies on the next boot.
- The `sysctl` module is not part of `ansible.builtin` (it lives in `ansible.posix`), so the kernel layer uses `copy` and `command` to stay dependency-free.

## Test run (WSL Ubuntu 24.04)

- ansible-lint: Passed, 0 failures, 0 warnings (profile `production`)
- First run: `PLAY RECAP localhost : ok=13 changed=6 failed=0 skipped=2`
- Second run (idempotency): `PLAY RECAP localhost : ok=11 changed=0 failed=0 skipped=3`

On the test machine `pam_limits.so` was not present in `/etc/pam.d/common-session`, so the `lineinfile` task is not a no-op there.
