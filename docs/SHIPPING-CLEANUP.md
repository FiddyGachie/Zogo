# Shipping cleanup

Changes are in the working tree, uncommitted. Baseline: HEAD `32d89fb`.

## Removed

| Path | Reason and evidence |
| --- | --- |
| `zogo/__init__.py`, `zogo/scripts/__init__.py` | Top-level duplicate of the packaged `skeleton/packages/platform_core/zogo/` namespace. Both defined `zogo`, so mypy rejected the pair and `pythonpath = ["."]` made tests import the stale copy. |
| `zogo/scripts/seed.py` | Older copy of `skeleton/packages/platform_core/zogo/scripts/seed.py` (`git diff --no-index`: the packaged copy only adds a usage docstring, a root path fixed for its depth and a no-driver-text comment). `tests/unit/test_seed.py` and `scripts/start_and_check.py` import `zogo.scripts.seed`, which now resolves to the packaged file. |
| `zogo/scripts/evaluate_cloud.py` | Not a duplicate: it was the only copy, and `scripts/evaluate_cloud.py` imports it. **Moved** to `skeleton/packages/platform_core/zogo/scripts/evaluate_cloud.py` with `ROOT = parents[4]`. Output is byte-identical to `docs/evidence/cloud-evaluation.json` (same SHA-256). |
| `PACK-CONTENTS.md` | Manifest of the original 50-file starter pack ("Total files: 50"), stale, and also listed itself. No file references it (`git grep`). |
| `scripts/probe_db.py` | One-off probe of the admin role's capabilities. No importer, no doc, no test references it (`git grep probe_db` finds nothing). |
| `apps/zogo-cloud/domain/zogo_cloud/evaluation/__init__.py`, `repositories/__init__.py`, `services/__init__.py` | Docstring-only stub packages. Nothing imports `zogo_cloud.evaluation`, `.repositories` or `.services` (`git grep`; the `.repositories` hits are Home's own package). |
| `apps/status-desk/web/tsconfig.tsbuildinfo` | Tracked TypeScript build cache. `*.tsbuildinfo` is now in `.gitignore`. |
| 14 `.gitkeep` files: `apps/zogo-cloud/domain`, `apps/zogo-home/domain`, `migrations`, `skeleton/packages/contracts`, `skeleton/packages/observability`, `skeleton/packages/platform_core`, `skeleton/packages/ui`, `skeleton/api/zogo_api`, `tests/contract`, `tests/e2e`, `tests/fixtures`, `tests/integration`, `tests/unit`, `skeleton/worker` | Each directory now has tracked content. |

### Renamed and replaced

| Old | New | Why |
| --- | --- | --- |
| `scripts/start_and_check.py` and `.ps1` | `scripts/dev.py` and `scripts/dev.ps1` | `dev.py` keeps the same checks and safety gates and adds `setup`, `migrate`, `seed`, `start`, `check` and `stop`. Output moved from `build/start_and_check/` to `build/dev/`. `--no-db` and `--keep-running` are gone (use `start` plus `check`). README updated. |
| `tests/unit/test_start_and_check.py` | `tests/unit/test_dev_script.py` | Follows the script. Tests added for the parser, preflight names, report aggregation, canary redaction, pid file and kill commands. |

## Not removed: owner decision needed

| Candidate | Why it was kept |
| --- | --- |
| `CLAUDE.md` | Not a copy of SPEC or DESIGN: it holds the engineering rules, and `.kiro/agents/backend-engineer.md` loads it as a resource. It does overlap `.kiro/steering/*`. Decide whether Kiro steering replaces it. |
| `scripts/check_*.py`, `release_gate.py`, `record_evidence.py`, `run_demo_scenario.py`, `build_template_archive.py`, `check_db_awake.py`, `rehearse_db_restore.py`, `merge_junit.py` | No importers, but they are CLI entry points named in specs, runbooks or CI (`docs/runbooks/database-paused.md`, reuse-validation spec). Not dead. |
| `scripts/zogo_release/{claims,docs,hosted,hosting,security,setup}/__init__.py` | Empty packages, but the reuse-validation spec names them as future homes. Protected by the task. |
| Library modules with no non-test importer: `apps/zogo-cloud/domain/zogo_cloud/{agent/citations,forecast/builder,ingest/parsers,scans/importer}.py`, `skeleton/packages/agent-runtime/agent_runtime/{strands_adapter/gateway_model,strands_adapter/tool_bridge,tools/mcp}.py`, `skeleton/packages/mission-core/mission_core/{domain/deadlines,services/evidence_service}.py`, `skeleton/packages/model-gateway/model_gateway/resilient.py`, `skeleton/worker/zogo_worker/unit_of_work.py` | Tests exercise them and specs require them, but production code never imports them. They are either unfinished wiring or dead. Needs the feature owner. Note `scans/importer.py` and `agent/definition.py` also fail mypy (see below) and `definition.py` imports `zogo_agent_runtime.schemas.definition`, a module that does not exist. |
| `skeleton/packages/platform_core/zogo/scripts/evaluate_cloud.py` | Returns constant `"1.0000"` precision and recall and only checks fixture counts. `docs/evidence/cloud-evaluation.json` therefore does not measure false positives or negatives. Conflicts with the "report false positives and false negatives" requirement. |
| `scripts/check_reuse_boundary.py:136` | Contains `(entry in path or True)`, which is always true. |
| `config/mcp-tools.json`, `config/model-profiles.example.json` | Required by the agent-runtime spec. Only `config/model-profiles.json` is read at runtime. Kept. |
| `docs/evidence/strands-probe-results.json` | A recorded probe result, listed under `docs/evidence/`. Kept by rule. |
| `test-results/`, `build/`, `.hypothesis/` | Untracked and git-ignored local output. Not part of the repo. |

## Lint and type status

- `uv run ruff check`: 260 findings at the start, 0 now. `ruff format` reformatted 78 files and safe autofixes sorted imports and removed unused imports (81 files touched, mechanical). Hand fixes: removed 6 unused locals, an `assert` used for type narrowing in `apps/zogo-home/domain/zogo_home/ingestion.py` is now an explicit `RuntimeError`, SHA-1 git blob IDs in `local_fixture.py` pass `usedforsecurity=False`, `# noqa` on long prose strings, jitter `random` and the demo-scenario `urlopen`. `pyproject.toml` now ignores `E402`, `S603` and `S607` under `scripts/**` and `S603`, `S607` under `tests/**` (CLI bootstrap and fixed-argument git/uv calls).
- `uv run mypy`: 79 errors at the start, 67 now in 21 files: `apps/zogo-cloud/domain` 30, `skeleton/packages/agent-runtime` 19, `tests/unit` 8, `skeleton/packages/model-gateway` 5, `skeleton/migrations/versions` 3, `apps/zogo-home/domain` 2. They are type-modelling problems in domain code (`Literal` fields assigned `str`, `object`-typed ports, `**dict` into dataclasses) and need the owners. Fixed here: `callable` used as a type in `resilient.py`, missing re-exports in `agent_runtime/runtime.py` (`__all__`), a missing `defusedxml` stub.
- Test isolation bug fixed: `tests/unit/test_integration_support.py` left a process-wide SQLAlchemy `connect` listener that ran Postgres `SET` statements, which broke 20 SQLite tests in `test_repositories.py` when the whole unit suite ran (reproduced at HEAD in a temporary worktree, since removed).
