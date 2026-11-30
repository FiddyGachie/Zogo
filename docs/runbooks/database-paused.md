# Database paused runbook

1. Restore or resume the database in the provider console.
2. Run `uv run python scripts/check_db_awake.py`.
3. Check `GET /api/v1/ready`.
4. If restore is needed, run `uv run python scripts/rehearse_db_restore.py --target <empty database url>`.
5. Expected restore duration: 15 minutes, subject to provider verification.
