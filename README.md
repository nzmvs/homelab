# Homelab

RKE2 + Flux. [Infrastructure](clusters/homelab/infrastructure.yaml) reconciles before
[apps](clusters/homelab/apps.yaml). The [homelab CA](clusters/homelab/cert-manager-ca.yaml)
reconciles after infrastructure, because it uses cert-manager's resource types, and does not gate apps.

[Knowledge bundle](knowledge/index.md) · architecture and dependencies (OKF).

| Component | Namespace |
| --- | --- |
| [Flux](clusters/homelab/flux-system/) | `flux-system` |
| [Local Path Provisioner](infrastructure/local-path-provisioner/) | `local-path-storage` |
| [cert-manager](infrastructure/cert-manager/helm.yaml) + [homelab CA](infrastructure/cert-manager/ca/ca.yaml) | `cert-manager` |
| [Garage](infrastructure/garage/helm.yaml) (chart 0.10.7) + [R2 backup](infrastructure/garage/backup.yaml) | `garage` |
| [CloudNativePG](infrastructure/cloudnative-pg/helm.yaml) + [Barman](infrastructure/plugin-barman-cloud/helm.yaml) | `cnpg-system` |
| [PostgreSQL](apps/postgres/cluster.yaml) | `postgres` |
| [Homepage](apps/homepage/) | `homepage` |
| [Prometheus / Alertmanager / Grafana](infrastructure/monitoring/helm.yaml) | `monitoring` |

## Access

[Homepage](http://homepage.k8s.lan) links to the monitoring UIs.
[Hosts-file setup](docs/homepage.md#lan-addresses).
HTTP, restricted to `192.168.0.0/24`; Grafana allows anonymous editing.
Garage S3 `https://s3.k8s.lan` and web UI `https://garage.k8s.lan` (admin token login):
same allowlist, TLS from `homelab-ca` ([client CA setup](docs/garage.md#operations)).

PostgreSQL: `192.168.0.40:30432` or `pg-rw.postgres.svc.cluster.local:5432`.
Database/user: `homelab`; Secret: `postgres/pg-homelab`.

## Runbooks

- [PostgreSQL backups and restore](docs/postgres-backups.md) · [Rebootstrap](docs/postgres-rebootstrap.md)
- [Backup alerts](docs/backup-alerts.md) · [Grafana](docs/grafana.md)
- [Homepage](docs/homepage.md) · [Garage](docs/garage.md) · [Telegram](docs/telegram-alerts.md)
- [Node AppArmor profile](docs/node-apparmor.md) · temporary fix for containerd signals

## Runbook tasks

```sh
go-task --list
go-task validate
go-task knowledge:check
go-task monitoring:check
```

Default context: `homelab`; override with `KUBE_CONTEXT=...`. Preview: `--dry`.
Requires kubectl, Helm, Python/PyYAML and SOPS; Docker for image/alert checks.
