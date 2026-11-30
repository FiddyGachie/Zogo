# Hosting Matrix — To Be Verified Before Launch

This pack does not verify hosting provider or free-tier quotas. Choose providers only after checking current terms.

## Component verification

| component | provider | plan | verified_on | source_url | quota_summary | sleep_or_pause_behaviour | worker_support | runtime_version | cost_risk | acknowledged_by | fallback | verified_by |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| frontends | (unselected) | (unselected) | | | | | | | uncapped | | none recorded | |
| API | (unselected) | (unselected) | | | | | | | uncapped | | none recorded | |
| worker | (unselected) | (unselected) | | | | | | | uncapped | | none recorded | |
| PostgreSQL | (unselected) | (unselected) | | | | | | | uncapped | | none recorded | |
| object storage | (unselected) | (unselected) | | | | | | | uncapped | | none recorded | |
| model inference | (unselected) | (unselected) | | | | | | | uncapped | | none recorded | |
| observability | (unselected) | (unselected) | | | | | | | uncapped | | none recorded | |

## Provider facts

| provider | fact_key | value | verified_on | source_url | verified_by |
|---|---|---|---|---|---|
| Supabase | pause_threshold_days | | | | |
| Supabase | active_free_projects | | | | |

## Review procedure

Every figure is reverified before a release and before a public demo. Provider facts must have a
dated `https://` source and a named verifier. No script or model generates these facts.

| Component | Candidate | Must verify |
|---|---|---|
| Frontends | AWS Amplify Hosting / equivalent static hosting | Build minutes, bandwidth, custom domains |
| Python API | Render / Railway / AWS Lambda-compatible design | Sleep behavior, Python runtime, persistent process, cost |
| Mission worker | Same provider's background worker or durable queue | Long-running process support and pricing |
| PostgreSQL | Supabase / Neon / managed Postgres | Pause policy, storage, connection limits, backups |
| Object storage | Supabase Storage / S3-compatible | Quota, egress, signed URL support |
| Model inference | Fireworks or another Strands-compatible provider | Current model IDs, endpoint compatibility, credits and pricing |
| Observability | Grafana Cloud / OTLP-compatible service | Ingest and retention quotas |

The architecture must remain portable if a free tier changes. Keep provider-specific configuration behind adapters and deployment manifests.
