# Task 6 (bonus) – A few cores at 100 %, the rest at 20 %, load is not from userland

**What the symptom already says.** Uneven load across cores, and `top`/`htop` showing it is not `us` (user) time, means the time is going into `sy` (kernel), `si` (softirq), `hi` (hardirq), `wa` (I/O wait) or `st` (steal). On a high-traffic server the usual suspect is interrupt handling for the network card pinned to a handful of cores. I confirm that first, then look at the rarer causes.

## 1. Classify the load, per core

```bash
mpstat -P ALL 1 5          # per-core breakdown: %usr %sys %irq %soft %iowait %steal
top -1                     # or htop; press 1 in top to show every core
```

- `%soft`/`%irq` high on the hot cores → interrupt / softirq handling (network, most likely).
- `%sys` high → kernel work: syscalls, spinlock contention, memory management, conntrack, firewall rules.
- `%iowait` high → storage; the core is idle but blocked on I/O.
- `%steal` high → the hypervisor is taking the CPU; irrelevant on bare metal, decisive on a VM.

Which kernel threads are busy:

```bash
ps -eo pid,psr,pcpu,comm --sort=-pcpu | head -20   # ksoftirqd/N, kworker, kswapd, khugepaged, migration/N
```

`ksoftirqd/N` at the top, with N matching the hot cores, confirms softirq saturation on those cores.

## 2. Interrupts and softirqs: who is hitting which core

```bash
cat /proc/interrupts            # which IRQs (NIC queues: eth0-TxRx-0..n) land on which CPU; watch the deltas
watch -n1 'grep -E "eth|mlx|ixgbe|virtio" /proc/interrupts'
cat /proc/softirqs              # NET_RX / NET_TX / TIMER / BLOCK per core
cat /proc/irq/<irq>/smp_affinity_list   # affinity of each NIC queue IRQ
systemctl status irqbalance
ethtool -l <iface>              # how many RX/TX queues the NIC supports vs how many are in use
ethtool -S <iface> | grep -iE 'drop|miss|err|no_buff'
ethtool -k <iface> | grep -E 'gro|lro|tso|gso'   # offloads on or off
```

Typical findings:

- the NIC has 16 queues but only 4 are enabled (`ethtool -l`: combined 4) — all RX load on 4 cores;
- all queue IRQs have the same `smp_affinity` (CPU0, or the first NUMA node) because `irqbalance` is off, misconfigured, or was overridden by a tuning script;
- virtio/single-queue NIC on a VM: one queue, one core, by design;
- offloads disabled, so every packet is processed individually in softirq.

## 3. If it is `%sys`, not softirq: what the kernel is doing

```bash
perf top -g                     # kernel symbols: nf_conntrack_*, _raw_spin_lock, copy_user, tcp_*, ext4_*
perf record -a -g -- sleep 10 && perf report
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
nft list ruleset | wc -l        # thousands of rules evaluated per packet costs kernel time
dmesg -T | tail -100            # "nf_conntrack: table full", NIC resets, page allocation failures
```

Memory-related kernel work that pins cores:

```bash
free -m; vmstat 1 5                             # si/so (swap), high `sy` with memory pressure
cat /sys/kernel/mm/transparent_hugepage/enabled  # THP compaction (khugepaged, kcompactd) is a known latency killer for Java
grep -E 'thp|compact' /proc/vmstat
numastat -p <java_pid>; numactl -H               # Java heap spread across NUMA nodes → remote memory traffic
```

For `%iowait`: `iostat -x 1 5` (`%util`, `await`), `iotop`, and which device — a backup or log rotation hammering one disk.

## 4. Is the application pinned?

Even when the load is not userland, the Java process decides where the traffic lands:

```bash
taskset -cp <java_pid>                               # CPU affinity of the JVM
cat /sys/fs/cgroup/system.slice/<unit>/cpuset.cpus    # cgroup cpuset limits on the service
systemctl show <unit> -p CPUAffinity -p AllowedCPUs
```

A JVM restricted to 4 cores with the NIC IRQs on the same 4 cores is the worst case: application and kernel compete for the same CPUs while the other 28 idle.

## 5. Fixes, in the order I would apply them

1. **Spread the NIC queues**: enable all hardware queues (`ethtool -L <iface> combined <n>`), let `irqbalance` run, or set `smp_affinity_list` per queue so each queue lands on a different core on the NUMA node the NIC is attached to.
2. **RPS/XPS** (`/sys/class/net/<iface>/queues/rx-*/rps_cpus`) when the NIC itself has too few queues — software steering of packets across cores.
3. **Offloads and ring buffers**: enable GRO/TSO/GSO, raise RX ring size (`ethtool -G`) to stop drops that cause retransmits and more work.
4. **Kernel-side cost**: shorten the firewall rule set, raise `nf_conntrack_max` and its hash size or exclude the high-traffic flows from conntrack (`notrack`).
5. **Memory**: THP to `madvise` or `never` for the Java tier, JVM heap pinned to one NUMA node (`numactl --membind`), enough RAM that `kswapd` never wakes up.
6. **Separate CPUs for app and kernel**: reserve a few cores for IRQ handling and give the JVM the rest (`isolcpus`/cpuset plus IRQ affinity), so neither starves the other.

Each change goes through the same monitoring that showed the problem: `mpstat` per-core graphs in Grafana, NIC drop counters, and the service latency. If the per-core graph flattens and latency drops, the change stays; if not, it is reverted. The alert itself is kept: uneven per-core load is a cheap early-warning signal for exactly this class of problem.
