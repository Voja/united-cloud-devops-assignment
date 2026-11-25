# Task 5 – 4 a.m. call: server "down", SSH over public network times out

**Given:** NOC reports one of the more important servers at a remote location as down; SSH over the public network times out. Other servers at the same location are reachable through a private network behind a shared switch. SSH on the server is not bound to a specific interface, so if sshd is running it listens on the private address too.

**Working rule:** outside-in and cheap-before-expensive. A timeout (not "connection refused") already tells me packets are being dropped somewhere, not rejected by a live sshd. Nothing gets rebooted until I know whether the box is dead, isolated, or just unreachable on one path.

## 0. Before touching anything (2 minutes on the phone)

- What exactly is "down": ICMP, a TCP check, an HTTP health check, or customer impact? An alert is not the same as impact.
- Since when, and does the **service** still work (traffic graphs, error rate)? A server can be invisible to monitoring and still serve.
- What changed in the last 24 h: deploy, config push, firewall change, maintenance window? 4 a.m. Friday is a classic window for backups, log rotation and scheduled jobs.
- Is only this host affected or the whole location? One host = host problem; whole location = uplink/router/power.

Then I open the monitoring for that host for the last few hours before it disappeared — load, disk, network throughput, conntrack, open files — the last minutes before silence usually show the cause.

## 1. From my side, over the public network

```bash
dig +short server.example.com          # does the name still resolve to the IP I expect
ping -c 3 <public_ip>
mtr -rwc 20 <public_ip>                # where does the path stop: my ISP, the DC edge, or the last hop
nc -vz -w 5 <public_ip> 22             # SSH port: timeout vs refused
nc -vz -w 5 <public_ip> <service_port> # is the service port alive even if SSH is not
```

I repeat `ping`/`nc` from a second vantage point (another location or a cloud VM) to rule out my own network. If `mtr` dies before the DC edge, this is an upstream/ISP problem and I call the provider, not the server.

## 2. From a neighbour on the private network

SSH to a healthy server at the same location, then:

```bash
ping -c 3 <private_ip>
arping -c 3 -I <priv_iface> <private_ip>   # L2: does the box answer ARP at all (works even if IP stack is misconfigured)
nc -vz -w 5 <private_ip> 22
ip neigh show <private_ip>                 # MAC present and REACHABLE?
```

This splits the problem in two:

- **Answers on private** → the host is alive; the fault is on the public path (NIC, bond/VLAN, route, firewall, upstream). Go to step 3.
- **No answer on private, not even ARP** → the host is really dead, frozen, or has lost both links. Go to step 4.

## 3. Host alive on private: why is the public side dead?

First prove the host is healthy, then look at the public path.

```bash
uptime; dmesg -T | tail -50               # recent reboot? kernel errors, NIC resets, OOM killer, I/O errors
df -h; df -i                              # full disk or inodes (sshd and logging fail in strange ways on a full /var)
free -m; top -bn1 | head -20              # memory pressure, runaway process
systemctl --failed; systemctl status ssh
journalctl -u ssh --since "2 hours ago"
ss -tlnp | grep ':22 '                    # sshd listening on 0.0.0.0 / specific address?
```

Then the public interface and path:

```bash
ip -br link; ip -br addr                  # is the public NIC UP, does it still have its address
cat /proc/net/bonding/bond0               # if bonded: which slave is active, link failure counts
ethtool <pub_iface> | grep -E 'Link|Speed'
ip route; ip rule                         # default route still via the public gateway? policy routing intact?
ping -c 3 <public_gateway>                # can the host reach its own gateway
nft list ruleset   # or iptables -S       # a DROP on the public interface explains "timeout" perfectly
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
dmesg -T | grep -i 'conntrack\|link is down\|link up'
```

The decisive test: run `tcpdump -ni <pub_iface> port 22` on the server while NOC retries SSH from outside.

- SYN arrives, no SYN-ACK → the host drops it: local firewall, rp_filter, asymmetric routing.
- SYN never arrives → the drop is upstream: switch port, VLAN, router ACL, provider.

For upstream I check the switch (port status, error counters, VLAN membership, MAC table) if I have access, otherwise the network team.

## 4. No answer on the private network either

- **Out-of-band**: iLO/iDRAC/IPMI. `ipmitool -I lanplus -H <bmc_ip> -U ... power status`, then the serial console (`sol activate`) or the web KVM. This shows a kernel panic, a box stuck in BIOS/GRUB, a hung kernel, or a machine that is simply off.
- If the console shows a panic or hang: capture the screen for the post-mortem, then power-cycle via IPMI.
- If IPMI is dead too: power/PDU or physical. Call DC hands — check PSU LEDs, power feed, cables, switch port LEDs.
- Not reachable but **not important enough to lose more sleep over**: never — the task says it is important, so it also means failing over the service now (DNS/LB/standby) and fixing the box in parallel.

## 5. The most elaborate fail scenario

Thursday 18:00: a new Java release is deployed. It ships with logging left at DEBUG. At the same time, the configuration run that goes with the release applies the fleet firewall role (nftables, default DROP on the public interface, allow rules generated from the CMDB).

This host's CMDB record is stale: the management network from which NOC and I connect over the public side is missing from its allow list. The rule set applies cleanly, the service ports are allowed, traffic keeps flowing, nobody notices — because the Ansible run reports "changed", not "broken".

03:30 Friday: the DEBUG logging has filled `/var` to 97 %. Logrotate starts at 03:30, tries to compress a multi-GB log and pushes the disk to 100 %. `rsyslog`/journald start failing writes, the Java application's logging threads block, request latency climbs. The health check used by monitoring runs **over the public interface** — and it has been dropped by the firewall since Thursday evening, but it only fires now because the monitoring also tracks the service latency, which crossed the threshold.

03:58: NOC sees the host red, tries SSH over the public IP — DROP, so it times out. Calls me.

What I find: ARP and SSH answer on the private side within a minute (step 2). `df -h` shows `/var` at 100 % (step 3), `nft list ruleset` shows the public DROP with an allow list that does not include our management range. `tcpdump` on the public NIC shows the SYNs arriving and nothing going back — the host itself is dropping them.

Two faults stacked: the firewall change made the host *invisible* from outside since Thursday, and the full disk is the reason it is now *actually* degrading. The alert was wrong about the cause and right that something was wrong.

Immediate fix: free the disk (remove rotated logs, set logging back to INFO, restart the application), add the management range to the nftables allow list on this host. Then the real fixes in daylight: CMDB record corrected and a check added so a host with a stale record fails the firewall role instead of silently locking people out; monitoring checks on **both** the public and the private path; disk-usage alert at 80 % with prediction; log level as part of the release checklist; the firewall role deploys with a 10-minute automatic rollback unless confirmed over SSH.

## 6. After the fire

Short note to NOC and the on-call channel: what was wrong, what was done, what is still at risk. Post-mortem on Monday, blameless: timeline, the two root causes, and the action items above with owners. The point of the 4 a.m. call is not the fix; it is that the same call does not happen again.
