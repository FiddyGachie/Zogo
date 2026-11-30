# ZOGO Status Desk demo runbook

## Preconditions
Seeded Status Desk components and a test database.
## Preflight
Run database and hosting preflight commands.
## Steps
### preflight
Check API readiness.
### review
Launch `status_desk_review_components`.
### publish
Launch `status_desk_publish_notice` and approve the action.
### verify
Read back the published notice digest.
## Reset
Re-seed Status Desk and remove test notices.
## If a step fails
Report the failed verification or expired approval honestly.
