# Garage (S3-compatible object storage)

Cluster-wide single-node [Garage](https://garagehq.deuxfleurs.fr/) S3-compatible object store in namespace `garage`, available to all cluster workloads and LAN clients. It is installed from Garage's official Helm chart ([helm.yaml](../infrastructure/garage/helm.yaml), chart `garage` 0.10.7, Garage v2.6.0) with the [Kubernetes guide](https://garagehq.deuxfleurs.fr/documentation/cookbook/kubernetes/) settings for a single node. It is part of the [`infrastructure`](../clusters/homelab/infrastructure.yaml) Flux Kustomization; its `s3.k8s.lan` certificate is issued once [`cert-manager-ca`](../clusters/homelab/cert-manager-ca.yaml) has created the CA.

## Configuration

- `singleNode: true`: one StatefulSet replica started with `--single-node`, `replication_factor = 1`
- `dbEngine: sqlite`: Garage's docs warn that the chart default, LMDB, can corrupt after an unclean shutdown
- `metadataAutoSnapshotInterval: 1h`: see [Metadata snapshots](#metadata-snapshots)
- `kubernetesSkipCrd` and `noClusterRole`: the `GarageNode` CRD comes from [crd.yaml](../infrastructure/garage/crd.yaml), so Garage only gets a namespaced Role
- PVCs `meta-garage-0` (`1Gi`) and `data-garage-0` (`20Gi`) on `local-path-retain`

## Endpoints

- In-cluster S3 API: `http://garage.garage.svc.cluster.local:3900` (region `garage`, path-style)
- LAN HTTPS S3 API: `https://s3.k8s.lan` (chart Ingress on Traefik `websecure` with `homelab-ca` and the `192.168.0.0/24` [allowlist](../infrastructure/garage/lan-access.yaml))
- Web UI: `https://garage.k8s.lan` ([ingress-ui.yaml](../infrastructure/garage/ingress-ui.yaml), same allowlist and CA, listed on Homepage); sign in with `GARAGE_ADMIN_TOKEN` from `sops -d infrastructure/garage/secrets.sops.yaml`
- Admin API and `/metrics` (port `3903`, Service `garage-admin`): reachable through the same host; the admin API needs `GARAGE_ADMIN_TOKEN`, `/metrics` needs `GARAGE_METRICS_TOKEN`

## Secrets

[secrets.sops.yaml](../infrastructure/garage/secrets.sops.yaml) (`garage-secrets`) holds `rpcSecret` (the key name the chart's `existingRpcSecret` expects), `GARAGE_ADMIN_TOKEN` and `GARAGE_METRICS_TOKEN`. Generate it once:

```sh
go-task garage:setup
```

To rotate, run `go-task garage:setup -- --replace` and increment the `homelab/secrets-revision` pod annotation in [helm.yaml](../infrastructure/garage/helm.yaml) in the same commit. Garage reads the secrets only at startup; the annotation change restarts the pod.

## Provisioning a bucket for an app

Each app gets its own bucket and scoped S3 access key (`GK` + 24 hex chars, 64-hex secret) stored in that app's own SOPS Secret. After Flux reconciles `infrastructure` and the app's Secret exists in the cluster:

```sh
go-task garage:provision -- \
  --bucket <bucket-name> \
  --secret-namespace <app-namespace> \
  --secret-name <app-secret> \
  --key-name <app-name>
```

The helper calls the Garage admin API through `kubectl port-forward`, so neither the admin token nor the app secret appears in a command line. It is idempotent: it creates the bucket if missing, imports the keypair, grants the app read, write and owner, and grants the backup key read so the bucket is included in the [R2 backup](#r2-backup). Buckets provisioned before `garage-backup` existed need a rerun.

If the key ID already exists in Garage with a different secret, the helper stops. Garage cannot change a key's secret or reuse a deleted key ID, so rotate by giving the app's Secret a new access key ID and secret, rerun the helper, then delete the old key:

```sh
kubectl --context homelab -n garage exec statefulset/garage -- /garage key delete --yes <old-access-key-id>
```

## Metadata snapshots

Garage snapshots its SQLite metadata database every hour (first 30 minutes after start, then every 60 to 72 minutes) into `/mnt/meta/snapshots/<UTC time>/db.sqlite`, keeping the two newest. Garage refuses intervals under 10 minutes and fails to start with an unrelated-looking panic. Take one on demand:

```sh
kubectl --context homelab -n garage exec statefulset/garage -- /garage meta snapshot
```

Local snapshots recover a corrupted database (for example after an unclean shutdown), not a lost disk. With one replica, a restore loses every bucket, key and object change made after the snapshot. To restore:

1. Stop Garage through Git: set `garage.singleNode: false` and `deployment.replicaCount: 0` in [helm.yaml](../infrastructure/garage/helm.yaml) (the chart pins one replica while `singleNode` is on).
2. From a helper pod mounting `meta-garage-0` (the Garage image has no shell), move `db.sqlite`, `db.sqlite-wal` and `db.sqlite-shm` aside and copy the chosen `snapshots/<UTC time>/db.sqlite` to `db.sqlite`.
3. Revert step 1, then run `kubectl --context homelab -n garage exec statefulset/garage -- /garage repair -a --yes tables`.

See Garage's [recovery guide](https://garagehq.deuxfleurs.fr/documentation/operations/recovering/#corrupted_meta).

## R2 backup

CronJob [`garage-backup`](../infrastructure/garage/backup.yaml) runs rclone nightly at 03:30 Europe/Stockholm and writes to R2 bucket `homelab-garage-backups`, encrypted client-side with rclone crypt (file and folder names and contents):

- `current/meta/`: Garage's documented metadata backup set (`snapshots/`, `cluster_layout`, `data_layout`, `node_key`, `node_key.pub`), read from `meta-garage-0` mounted read-only
- `current/objects/<bucket>/`: every bucket the backup key can read, synced over the S3 API
- `deleted/<date>/`: files removed or replaced in `current/` on that date, purged after 30 days

Setup, once:

1. In Cloudflare, create R2 bucket `homelab-garage-backups` and give an API token Object Read & Write on it. The current token is shared with the PostgreSQL backups (`postgres/r2-credentials`), so either namespace's Secret can modify both buckets.
2. Run `go-task garage:backup-setup` and enter the token's keys. It writes `infrastructure/garage/backup-secrets.sops.yaml` (`garage-backup`) with the R2 keys, a generated Garage backup key and the rclone crypt `CRYPT_PASSWORD` and `CRYPT_SALT`.
3. Copy `CRYPT_PASSWORD` and `CRYPT_SALT` into your password manager. Without both, the R2 copy cannot be decrypted. Never regenerate them.
4. Commit, let Flux reconcile, then rerun `go-task garage:provision` for each existing bucket to grant the backup key read.

Check results with `go-task garage:status` and `go-task garage:backup-logs`.

### Restoring from R2

Configure rclone locally with the same three remotes as [backup.yaml](../infrastructure/garage/backup.yaml) (`r2`, `crypt` over `r2:homelab-garage-backups`, and `garage` through `kubectl -n garage port-forward svc/garage 3900` with an app key that can write the bucket). The crypt passwords must be obscured with `rclone obscure`.

- Lost disk or node: let Flux deploy an empty Garage, run `go-task garage:provision` for each app, then `rclone copy crypt:current/objects/<bucket> garage:<bucket>`. Use `crypt:deleted/<date>/objects/<bucket>` to recover a file deleted or replaced on that date.
- Lost metadata volume with the data volume intact: stop Garage as in [Metadata snapshots](#metadata-snapshots), copy `crypt:current/meta/` into `meta-garage-0`, copy the newest snapshot to `db.sqlite`, then start Garage and run the table repair.

## Operations

```sh
go-task garage:status
go-task garage:logs
go-task garage:backup-logs
go-task garage:export-ca
```

To reach `https://s3.k8s.lan` from this machine, add `s3.k8s.lan` to `/etc/hosts` (`192.168.0.40`) and point S3 clients at the CA that `export-ca` writes to `${XDG_DATA_HOME:-~/.local/share}/homelab/homelab-ca.crt` (for example `AWS_CA_BUNDLE`). Keep it out of the system trust store; the CA is name-constrained to `k8s.lan`. If the LAN changes, update the [allowlist](../infrastructure/garage/lan-access.yaml).
