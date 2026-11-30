# Kiro Development Workflow

## Start
1. Open the repository root in Kiro IDE.
2. Confirm `.kiro/steering/` files are loaded.
3. Read `SPEC.md`, `DESIGN.md`, `CLAUDE.md` and the relevant feature spec.
4. Select the relevant spec in Kiro and ask it to analyse requirements for gaps.
5. Review design and task dependencies before execution.

## Implement
- Execute one task or one small dependency wave at a time.
- Use the custom backend/frontend/security/test agents where useful.
- Ask Kiro to show files changed and tests run.
- Do not run all tasks in parallel when they share schema or interface dependencies.
- Keep migrations backward-compatible where possible.

## Validate
- Run formatting, lint, type checks and targeted tests.
- Run full tests at the end of each phase.
- Check authorization-denial and cross-tenant cases.
- Inspect mission records and evidence in the UI.
- Test restart/resume and idempotency before claiming durability.

## Kiro hooks
Hooks are committed JSON files under `.kiro/hooks/`. Inspect them before enabling. The included hooks reference workspace commands; adapt them to actual package scripts once those exist. If a hook command fails because a script has not yet been created, fix the script or temporarily disable that hook rather than masking the failure.

## Change management
When architecture or scope changes:
1. Update `SPEC.md` / `DESIGN.md`.
2. Update affected `.kiro/specs/<feature>/requirements.md`.
3. Update design and tasks.
4. Add or revise tests.
5. Record decision and migration impact.
