---
inclusion: always
---
# Technology and Constraints

- Frontend: React + TypeScript + Vite.
- API: Python + FastAPI + Pydantic.
- Agents: Strands Agents Python SDK behind an internal runtime interface.
- Data: PostgreSQL + Alembic migrations.
- Auth: OIDC-compatible adapter; Supabase Auth is initial reference candidate.
- Storage: S3-compatible adapter; Supabase Storage is initial reference candidate.
- Model gateway: provider-neutral; Fireworks is an initial candidate only.
- Observability: OpenTelemetry; Grafana optional.
- JS package manager: pnpm. Python package manager: uv.
- Tests: pytest, Vitest, Playwright.

Constraints:
- No Docker prerequisite.
- No Kubernetes.
- No microservice-per-module architecture.
- No unrestricted agent tools.
- No client-trusted tenant IDs.
- No success state without verification.
- Pin versions only after compatibility is tested; document versions and provider quotas.
