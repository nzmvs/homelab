# Incident: PostgreSQL unavailable, 2026-11-13 to 2026-11-17

PostgreSQL `pg` accepted no connections from 2026-11-13 15:14 to 2026-11-17
18:34 UTC. Kernel 7.0.0-43 caused AppArmor to deny signals between processes
in a container. PostgreSQL needs these signals. A patched AppArmor profile on
the node and an immediate restart repaired PostgreSQL. A backup and other
actions are open (see [Actions](#actions)).

## Impact

- **Duration:** 4 days 3 hours. Not confirmed: the node was off from about
  2026-11-13 15:18 to 2026-11-15 21:14. The AppArmor fault caused the other
  45 hours.
- **Clients:** LAN clients on `192.168.0.40:30432`, the CloudNativePG
  operator, the metrics exporter and the backups could not connect. No
  application in this repository uses `pg`.
- **Backups:** the last good backup is `pg-nightly-20261113020000`. The runs
  from 2026-11-14 to 2026-11-17 failed or did not start.
- **Data:** clients could not write data during the incident. Three crash
  recoveries completed without errors. There is no evidence of data loss.

## Cause

1. Apt installed kernel 7.0.0-43 on 2026-11-11 as an automatic package. The
   node started this kernel for the first time on 2026-11-13 15:12.
2. Container processes have the AppArmor label
   `cri-containerd.apparmor.d//&unconfined`. The default containerd profile
   allows signals only to the peer `cri-containerd.apparmor.d`.
3. With kernel 7.0.0-43, AppArmor also denies the signals between PostgreSQL
   processes. These signals fail with `Permission denied`.
4. PostgreSQL wakes its own processes with `SIGURG` and ignores a failed
   signal. The checkpoint started only after its 300 s timeout. New logins did
   not complete. They filled all 100 connection slots in a few minutes.

On kernel 7.0.0-38, the stacked label also occurred, but AppArmor denied no
PostgreSQL signal. Upstream reports the change from Ubuntu kernel 7.0.0-41
([containerd#14485](https://github.com/containerd/containerd/issues/14485)).

## Detection

- Alertmanager sent `PostgreSQLMetricsUnavailable` and
  `PostgreSQLBackupMetricsMissing` to Telegram from 2026-11-15 21:31 UTC. It
  sent them again every 6 hours. No delivery failed.
- The administrator reacted after the repeat at 2026-11-17 03:51 UTC
  (04:51 local time). This was 30 hours after the first alert.
- The pod showed `Ready` during the fault. No alert stated that PostgreSQL
  refused connections.
- Prometheus and Alertmanager run on the same node. They cannot send an alert
  when the node is off.

## Resolution

All times are UTC on 2026-11-17. The procedure is in
[Node AppArmor profile for containerd signals](node-apparmor.md).

| Time | Action and result |
| --- | --- |
| 18:16:52 | The administrator loaded the patched profile. It adds the two rules from containerd PR #14487. Signals were delivered from 18:17. |
| 18:25 | `SIGTERM` stopped 100 stuck connections. New logins still did not complete. |
| 18:34:11 | `pg_ctl stop -m immediate` stopped PostgreSQL. The new pod accepted connections at 18:34:17. |
| 18:36 | The two metrics alerts stopped. |

Alternatives that we did not use: boot kernel 7.0.0-38, set
`kernel.apparmor_restrict_unprivileged_unconfined=0`, or run `pg` without
AppArmor. Each alternative decreases security.

## Upstream status (2026-11-17)

- containerd merged the fix on 2026-11-16
  ([#14487](https://github.com/containerd/containerd/pull/14487)) and the 2.3
  backport on 2026-11-17 ([#14590](https://github.com/containerd/containerd/pull/14590)).
  No release contains it. The latest 2.3 release is v2.3.7.
- RKE2 will use the fix after a containerd release
  ([rke2#11755](https://github.com/rancher/rke2/issues/11755)). The latest RKE2
  releases contain containerd v2.3.7.

## Actions

| # | Action | Status |
| --- | --- | --- |
| 1 | Make a backup ([runbook](node-apparmor.md) section 8). The backup alerts are active. | Open |
| 2 | Commit the profile, the runbook, `taskfiles/node/` and this report. | Open |
| 3 | After each node reboot, do runbook section 9. | Open |
| 4 | Remove the profile when RKE2 contains containerd PR #14590 or #14591 (runbook section 11). | Open |
| 5 | Add an alert for "PostgreSQL refuses connections". | Open |
| 6 | Decide how critical alerts get a response in hours, not days. | Open |
| 7 | Find why the node was off. Confirm the times with `journalctl --list-boots`. | Open |
| 8 | Find the container process `kubectl` that caused 2.5 million signal denials. | Open |

## Evidence

AppArmor signal denials per boot (`journalctl -k`, peer
`cri-containerd.apparmor.d//&unconfined`, top five sender and signal pairs):

| Boot | Kernel | Denied senders |
| --- | --- | --- |
| 2026-10-20 | 7.0.0-38 | kubectl 2,519,584 urg; manager 98 urg; sh 2 int. No postgres. |
| 2026-11-13 | 7.0.0-43 | kubectl 204 urg; postgres 72 urg, 49 term, 10 pwr; prometheus-conf 9 urg |
| 2026-11-15 | 7.0.0-43 | kubectl 165,924 urg; postgres 16,823 urg, 193 term; manager 25; etcd 15 |

- Before the fix, `kill -TERM` to the shell's own child failed in `pg-1` and in
  `alertmanager`. `kill -0` succeeded.
- PostgreSQL settings: `checkpoint_timeout` 300 s, `authentication_timeout`
  60 s, `max_connections` 100, `superuser_reserved_connections` 3,
  `io_method` worker.
- On 2026-11-13, all containers started at about 15:13. Prometheus stopped
  with a normal stop at 15:17:44. The next start of all containers was 2026-11-15 21:14.
- The complete record is in the worklog, topic "Homelab / PostgreSQL",
  2026-11-17.
