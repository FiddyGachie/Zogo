# ZOGO Home demo runbook

## Preconditions
Simulator-only sensor scenario and fake model profile.
## Preflight
Run database and hosting preflight commands.
## Steps
### preflight
Check readiness. SIMULATED sensor events are not real household data.
### sensor-event
Emit a SIMULATED correlated sensor event.
### approve-simulation
Approve the exact SIMULATED containment action; approval window is 300 seconds.
### verify-simulation
Read back fresh SIMULATED sensor state.
## Reset
Stop the simulator and restore the seed scenario.
## If a step fails
Keep the failure visible. Do not present a SIMULATED action as physical protection.
