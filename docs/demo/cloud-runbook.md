# ZOGO Cloud demo runbook

## Preconditions
Seeded Cloud repository fixture and a disposable database.
## Preflight
Run database and hosting preflight commands.
## Steps
### preflight
Check API readiness.
### assessment
Launch the seeded risk assessment mission.
### approve
Approve with the Cloud approver Identity_Key; approval window is 900 seconds.
### verify
Inspect persisted evidence and independent verification.
## Reset
Restore the seeded database and scenario fixtures.
## If a step fails
Report the failed state honestly and recover database, model provider or approval as applicable.
