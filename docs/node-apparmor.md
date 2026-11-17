# Node AppArmor profile for containerd signals

This procedure installs a temporary AppArmor profile on the node
`hp-elitedesk-k8s-1`. The profile lets processes in one container send signals
to each other. Without it, PostgreSQL stops accepting connections. The cause
and the decision are in the
[incident report](incident-2026-11-13-postgres-signals.md).

Contents: 1 Before you start · 2 Find the fault · 3 Examine the node ·
4 Copy the profile file · 5 Install the profile · 6 Test the signals ·
7 Restart PostgreSQL · 8 Make a backup · 9 After each node reboot ·
10 Rollback · 11 Removal

## 1. Before you start

Use this procedure when both conditions are true:

- The node kernel is 7.0.0-41 or later.
- The containerd release on the node does not contain containerd PR #14487.

You need:

- SSH access to the node as `nzmvs@192.168.0.40`, with `sudo`. If you use an
  SSH alias for the node, use the alias in place of `nzmvs@192.168.0.40`.
- The workstation with this repository in `~/Work/homelab`.
- `kubectl` with the context `homelab`, and `go-task`.

Run all `go-task` commands in `~/Work/homelab`. Each step tells you where to
run the commands: on the workstation or on the node.

The file [`cri-containerd.apparmor.d`](../node/etc/apparmor.d/cri-containerd.apparmor.d)
is the default containerd profile for containerd v2.3.4-k3s1.36. It has two
more rules from containerd PR #14487. Flux does not manage this file.

## 2. Find the fault

1. On the workstation, run:

   ```sh
   go-task node:signals
   ```

   If the output shows `signals delivered`, stop. The node does not have the
   fault. If the output shows `signals denied`, continue.

2. On the node, run:

   ```sh
   uname -r
   sysctl kernel.apparmor_restrict_unprivileged_unconfined
   sudo journalctl -k -b -g 'apparmor="DENIED".*operation="signal"' | tail -3
   ```

3. Make sure that the results agree with these values:

   - The kernel is `7.0.0-41-generic` or later.
   - The sysctl value is `1`.
   - The log lines show `peer="cri-containerd.apparmor.d//&unconfined"`.

   If one result is different, stop. This procedure does not apply.

## 3. Examine the node

1. On the node, run:

   ```sh
   sudo cat /proc/$(pgrep -xo containerd)/attr/current
   command -v rootlesskit || echo absent
   ls /etc/apparmor.d/abi/3.0 /etc/apparmor.d/tunables/global /etc/apparmor.d/abstractions/base
   ```

2. Make sure that the results agree with these values:

   - The first command shows `unconfined`.
   - The second command shows `absent`.
   - The third command shows the three paths and no error.

3. If a result is different, change the repository copy of the profile file
   as this table shows. Then go to section 4.

   | Result on the node | Change in the profile file |
   | --- | --- |
   | containerd shows a profile name other than `unconfined` | After the comment `# Manager may send signals`, replace `unconfined` with that name |
   | `rootlesskit` shows a path | After the rule `signal (send,receive) peer=cri-containerd.apparmor.d//&unconfined,`, add `signal (receive) peer=<path>,` |
   | `abi/3.0` is missing | Remove the line `abi <abi/3.0>,` |
   | `tunables/global` is missing | Replace `#include <tunables/global>` with `@{PROC}=/proc/` |
   | `abstractions/base` is missing | Remove the line `#include <abstractions/base>` |

## 4. Copy the profile file

NOTE: The destination must contain a colon (`:`) after the host. Without the
colon, `scp` makes a local copy with the host as the file name.

1. On the workstation, copy the file to the home directory on the node:

   ```sh
   scp ~/Work/homelab/node/etc/apparmor.d/cri-containerd.apparmor.d nzmvs@192.168.0.40:cri-containerd.apparmor.d
   ```

2. On the workstation, compare the local file and the file on the node:

   ```sh
   sha256sum ~/Work/homelab/node/etc/apparmor.d/cri-containerd.apparmor.d
   ssh nzmvs@192.168.0.40 sha256sum cri-containerd.apparmor.d
   ```

3. Make sure that the two checksums are the same. If the second command shows
   `No such file or directory`, the file is not on the node. Do step 1 again.

4. On the workstation, look for a local copy in the current directory:

   ```sh
   ls nzmvs@* 2>/dev/null || echo none
   ```

   The output must be `none`. If it shows a file, remove that file. It is a
   local copy from an incorrect `scp` command.

## 5. Install the profile

CAUTION: Use only the file that you examined in sections 3 and 4. The profile
changes the AppArmor rules for all containers on the node.

1. On the node, compile the profile. This command does not load it:

   ```sh
   sudo apparmor_parser -Q -K ~/cri-containerd.apparmor.d
   ```

   The command must show no output. If it shows an error, stop. Do not
   install the file.

2. On the node, install the file:

   ```sh
   sudo install -m 0644 -o root -g root ~/cri-containerd.apparmor.d /etc/apparmor.d/cri-containerd.apparmor.d
   ```

3. On the node, load the profile. The new rules apply to the containers that
   run now:

   ```sh
   sudo apparmor_parser -r -v /etc/apparmor.d/cri-containerd.apparmor.d
   ```

   The output must be `Replacement succeeded for "cri-containerd.apparmor.d".`

4. On the node, make sure that the kernel replaced the profile:

   ```sh
   sudo journalctl -k --since -5min -g 'apparmor="STATUS"' | grep cri-containerd
   ```

   The output must show `operation="profile_replace"` and
   `name="cri-containerd.apparmor.d"`. If the output is empty, do step 3
   again.

   NOTE: The list in `/sys/kernel/security/apparmor/profiles` does not show
   the change. The default containerd profile has the same name.

## 6. Test the signals

1. On the workstation, run:

   ```sh
   go-task node:signals
   ```

   The output must show `signals delivered`.

2. On the node, run:

   ```sh
   sudo journalctl -k --since -2min -g 'apparmor="DENIED".*operation="signal"'
   ```

   Make sure that no line shows `peer="cri-containerd.apparmor.d//&unconfined"`.

3. If the signals are denied, do not restart PostgreSQL. Compare the log
   lines from step 2 with section 2. A different peer name shows a different
   fault.

## 7. Restart PostgreSQL

NOTE: Connections that stopped before the fix stay stuck, and they block new
connections. A normal shutdown cannot start: CloudNativePG first runs
`CHECKPOINT`, and that needs a free connection. For this reason, stop
PostgreSQL immediately. At the next start, PostgreSQL recovers from its
write-ahead log.

CAUTION: Do this section only after section 6 is satisfactory. If the
signals are denied, `pg_ctl` cannot stop PostgreSQL.

1. On the workstation, delete the pod:

   ```sh
   kubectl --context homelab -n postgres delete pod pg-1 --wait=false
   ```

2. On the workstation, stop PostgreSQL immediately in the old pod:

   ```sh
   kubectl --context homelab -n postgres exec pg-1 -c postgres -- pg_ctl stop -m immediate -D /var/lib/postgresql/data/pgdata
   ```

   The output must end with `server stopped`. If the output shows
   `Permission denied`, the signals are denied. Do section 6.

3. Monitor the pod:

   ```sh
   kubectl --context homelab -n postgres get pod pg-1 -w
   ```

   Wait until a new `pg-1` pod shows `2/2` and `Running`. This takes about
   one minute. Then stop the command with Ctrl-C.

4. Examine the cluster:

   ```sh
   go-task postgres:status
   ```

   Make sure that the status shows `Cluster in healthy state`. Make sure that
   the condition `ContinuousArchiving` is `True`.

5. Make sure that PostgreSQL accepts connections:

   ```sh
   kubectl --context homelab -n postgres exec pg-1 -c postgres -- psql -X -At -c 'select count(*) from pg_stat_activity'
   ```

   The output must be a number less than 20. A connection error or a number
   near 100 shows that the fault continues.

## 8. Make a backup

Make the backup through Git and Flux. Replace `YYYYMMDD` with the date.

1. On the workstation, make the file
   `apps/postgres/backup-manual-YYYYMMDD.yaml` with this content:

   ```yaml
   apiVersion: postgresql.cnpg.io/v1
   kind: Backup
   metadata:
     name: pg-manual-YYYYMMDD
     namespace: postgres
   spec:
     cluster:
       name: pg
     method: plugin
     pluginConfiguration:
       name: barman-cloud.cloudnative-pg.io
   ```

2. Add `- backup-manual-YYYYMMDD.yaml` to `resources` in
   `apps/postgres/kustomization.yaml`.

3. Run `go-task validate`. Make sure that it shows no error.

4. Commit the two files and push them to `main`. Flux applies the change.

5. Monitor the backup:

   ```sh
   kubectl --context homelab -n postgres get backups.postgresql.cnpg.io pg-manual-YYYYMMDD -w
   ```

   Wait until the phase is `completed`. If the phase is `failed`, read
   [PostgreSQL backups](postgres-backups.md).

## 9. After each node reboot

Do these steps after each reboot of the node until you do section 11.

1. On the workstation, run `go-task node:signals`. If the output shows
   `signals delivered`, stop. The profile is active.

2. If the output shows `signals denied`, on the node, make sure that the file
   has the two added rules:

   ```sh
   grep -c '//&unconfined,$' /etc/apparmor.d/cri-containerd.apparmor.d
   ```

   The output must be `2`. If the file is missing or different, do sections
   3 to 5 again.

3. Do section 5 from step 3. Then do sections 6 and 7.

## 10. Rollback

Use this section if the new profile causes a different problem. After the
rollback, the signals in containers are denied again.

1. On the node, remove the two added rules:

   ```sh
   sudo sed -i '/\/\/&unconfined,$/d' /etc/apparmor.d/cri-containerd.apparmor.d
   grep -c '//&unconfined,$' /etc/apparmor.d/cri-containerd.apparmor.d
   ```

   The `grep` output must be `0`.

2. On the node, load the profile:

   ```sh
   sudo apparmor_parser -r /etc/apparmor.d/cri-containerd.apparmor.d
   ```

   The loaded profile is now the same as the default containerd profile.

## 11. Removal

Do this section when RKE2 contains a containerd release with the fix.

1. On the workstation, find the containerd version:

   ```sh
   kubectl --context homelab get node hp-elitedesk-k8s-1 -o jsonpath='{.status.nodeInfo.containerRuntimeVersion}'
   ```

2. Read the release notes of that containerd version. Make sure that they
   contain PR #14590 (release 2.3) or PR #14591 (release 2.4). If they do not,
   stop. Keep the profile.

3. On the node, remove the file:

   ```sh
   sudo rm /etc/apparmor.d/cri-containerd.apparmor.d
   ```

CAUTION: Do the reboot at a time when the cluster can stop. A reboot stops
all cluster workloads for some minutes.

4. On the node, reboot:

   ```sh
   sudo reboot
   ```

   After the reboot, containerd loads its default profile.

5. On the workstation, run `go-task node:signals`. The output must show
   `signals delivered`. If the signals are denied, do sections 3 to 7 again.

6. In the repository, remove these items:

   - `node/etc/apparmor.d/cri-containerd.apparmor.d`
   - `taskfiles/node/` and the `node` include in `Taskfile.yml`
   - this procedure and its line in `README.md`
   - the AppArmor sentence and source in `knowledge/architecture.md`

7. Run `go-task validate` and `go-task knowledge:check`. Commit the change.

Upstream status: [containerd#14485](https://github.com/containerd/containerd/issues/14485),
[rke2#11755](https://github.com/rancher/rke2/issues/11755).
