# Task 4 – Infrastructure vision

**Assumed setup.** Two very different tiers: (A) bare-metal Java services where latency and throughput are the product, and (B) supporting services (CMDB, Jenkins, Nexus, GitLab) that tolerate a few minutes of downtime and run well virtualized. The tooling below is chosen so that both tiers end up in the **same** monitoring, logging and inventory, with one on-call view, while tier A is kept free of virtualization overhead.

**Guiding rules:** everything as code in Git; open source where the tool is a commodity, paid only where it buys real time; the CMDB is the source of truth and automation reads from it, so it cannot drift.

## Monitoring

- **Prometheus + Alertmanager** — pull model works the same for bare-metal and VMs; this is what I run today for application metrics. `node_exporter` on every host; on bare-metal I care about softirq, NIC drops, disk latency and CPU steal, not just "CPU %".
- **JMX exporter / Micrometer** for the Java tier — heap, GC pause time, thread pools. GC pauses are the number one silent latency killer on a Java box and they are invisible from the OS side.
- **Grafana** — single pane for metrics and logs; dashboards provisioned from Git, not hand-built.
- **Blackbox exporter** — synthetic HTTP/TCP checks from outside the host; "server up" is not "service answering".
- **IPMI / Redfish exporter** on bare-metal — disks, PSUs, fans, ECC errors. VMs do not have this problem; bare-metal dies through hardware.
- **Alertmanager routing**: paging to on-call (Opsgenie/PagerDuty or an SMS gateway), informational to NOC. Alerts on symptoms (latency, error rate), not on every metric.

## Provisioning

- **Bare-metal: PXE/iPXE + MAAS** (or Foreman) to install a golden OS image, then **Ansible** for configuration. A bare-metal node has no template to clone, so the reinstall path must be automated and fast — replacing a dead node should be under an hour and not depend on anyone's memory.
- **VMs: Packer-built templates on the hypervisor + Terraform (vSphere/Proxmox provider) + Ansible.** Today I raise VMs from templates and configure them with Ansible; I would put Terraform in front so that the *existence* of the VM is code as well, not just its configuration.
- **NetBox as CMDB** — racks, IPs, hardware, ownership; Ansible dynamic inventory reads from it. If a host is not in NetBox it does not get provisioned, so the inventory is always correct.
- **Java deploy**: artifact built in CI, stored in **Nexus**, deployed by Ansible as a tuned systemd service (heap, GC, `LimitNOFILE`, CPU pinning where needed). No container layer on the time-critical tier.

## De-provisioning

Automated reverse checklist driven by the CMDB state change to "decommissioned": remove from load balancer and DNS → drain → silence then delete monitoring targets → revoke certificates and secrets (**Vault** leases) → remove from Ansible inventory → wipe disks (bare-metal: secure wipe before the box leaves the rack) → release IP and IPMI address. Forgotten hosts are alert noise, security holes and licence cost; this is why it has to be a pipeline, not a ticket.

## Backup

- **Principle: back up state, not machines.** The bare-metal Java node is rebuildable from Nexus (artifact) + Git (config) + Ansible, so what is backed up is only runtime state, if any. The rebuild path is documented and tested, which is a better backup than a disk image.
- **Veeam** for the virtualized tier — agentless, hypervisor-native, instant restore; the standard with VMware. (Proxmox Backup Server if the hypervisor is Proxmox.)
- **Application-level backups** on top of VM backups: `gitlab-backup` plus config/secrets separately, Nexus blob store + DB, Jenkins `JENKINS_HOME` with jobs defined in Git (JCasC) so Jenkins itself is rebuildable.
- **restic/Borg to an S3-compatible target (MinIO)** for the application dumps, 3-2-1 rule, off-site copy. Quarterly restore drills — a backup that was never restored is a hope, not a backup.

## Hypervisor

- **VMware vSphere** is what I operate today (with some Hyper-V): mature, HA/DRS, Veeam ecosystem. The licensing changes since 2024 make it expensive, so for a new build I would evaluate **Proxmox VE (KVM)**: open source, API-driven, built-in backup, HA and Ceph, which fits a company that runs its own metal.
- **The Java tier stays on bare-metal, no hypervisor at all** — no steal time, NUMA and hugepages under control, NIC directly on the host. Hyper-V only where the workload is Windows-heavy.

## Log collecting

- **Grafana Alloy / Promtail (or Fluent Bit) as the agent** on every host, shipping journald, syslog and application logs.
- **Loki** as the store — I am currently moving application logs from Elastic to Loki in my environment; the reason is cost: Loki indexes only labels, storage is cheap object storage, and it sits in the same Grafana as the metrics, so an alert can jump straight to the logs of that host and minute.
- **Java logs as structured JSON** (logback JSON encoder) — no grok parsing, fields are queryable from day one.
- **Elastic/ELK** stays where full-text search or security analytics (SIEM) are required; it is the stronger tool there, and the more expensive one.

## Also in the picture

- **HashiCorp Vault** for secrets and short-lived certificates — nothing in Git or Ansible vars in plain text.
- **GitLab CI** as the pipeline engine (Jenkins kept only for what already runs on it), **Nexus** as the single artifact source for both Java builds and OS packages.
