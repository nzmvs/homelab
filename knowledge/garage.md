---
type: Object Storage
title: Garage
description: Shared cluster S3-compatible object storage on retained local storage.
generated: {by: antigravity/gemini, at: 2026-11-27T14:51:00+01:00}
sources:
  - resource: ../infrastructure/garage/kustomization.yaml
  - resource: ../infrastructure/garage/helm.yaml
  - resource: ../infrastructure/garage/backup.yaml
  - resource: ../docs/garage.md
---
# Shared object storage

Namespace `garage` runs Garage's official Helm chart as a single node
(`replication_factor = 1`, SQLite metadata, region `garage`) in `infrastructure`,
so any app can consume path-style S3 at
`http://garage.garage.svc.cluster.local:3900`; see [architecture](architecture.md).

Traefik exposes `https://s3.k8s.lan` over `websecure` with `homelab-ca` and
LAN allowlist; see [access](access.md). Client apps create per-app buckets and
scoped keys via `go-task garage:provision`.

Metadata (`1Gi`, hourly local snapshots) and data (`20Gi`) PVCs use
`local-path-retain`. A nightly encrypted rclone job copies them to R2; see
[backups](backups.md). Procedures live in the [Garage runbook](../docs/garage.md).
