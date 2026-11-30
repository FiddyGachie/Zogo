# Design Document: Reuse and Release Validation

## Overview

Reuse and Release Validation does not add product behaviour. It adds the checks, scripts, documents and evidence that show ZOGO is a reusable foundation and that a release claim rests on executed tests. This design implements the 25 requirements in `requirements.md`. Requirement numbers appear in brackets, for example [R2.4] for Requirement 2 criterion 4. Upstream specs are abbreviated PF (platform-foundation), ME (mission-engine), AR (agent-runtime), CS (cloud-security) and HS (home-safety).

The work falls into five groups.

| Group              | What it delivers                                                                                                                                                    | Requirements     |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------- |
| Reuse proof        | A third app (Status Desk) built from extension contracts, a core-edit guard, an import-direction check, an authoring guide with doc-tested samples, an app template | 1 to 6           |
| Portability proof  | One adapter contract suite for six adapter kinds, a conformance report, a clean-clone setup check on Windows and Linux, the CI workflow set                         | 7 to 9           |
| Deployment proof   | Per-app Deployment_Units, credential isolation tests, a dated hosting facts check, demo provisioning, hosted verification                                           | 10 to 13         |
| Aggregate evidence | Restart and resume, idempotency, injection, tenant isolation, observability and security suites selected by pytest markers                                          | 14 to 19, 22     |
| Release control    | An evidence register with digests, an evidence recorder, a release gate, a claims check, README rules, demo runbooks, spec upkeep                                   | 20, 21, 23 to 25 |

Every script in this design is a deterministic program over files, git history, JUnit or JSON artifacts, or HTTP responses. Pure decision logic (classification, counting, thresholds, claim matching) is kept in small functions with no I/O so that property-based tests can drive it. Process and network work stays in thin wrappers.

### Decisions encoded

| Decision                                       | Design consequence                                                                                                                                                                               |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| One library, many thin entrypoints             | All logic lives in the Python package `scripts/zogo_release/`. Each file in `scripts/` is a shim that parses arguments and calls one function. Tests import the library directly [R2.16, R3.11]. |
| Evidence is parsed, never typed                | `record_evidence.py` derives every count and result from an artifact it parses. It accepts no count option [R20.5, R20.8].                                                                       |
| The gate is offline                            | `release_gate.py` reads the repository and artifacts only. It imports no database driver and opens no socket [R21.17].                                                                           |
| Exit code convention                           | 0 means every check passed, 1 means at least one check failed, 2 means invalid arguments, missing input or malformed input. When both occur, 2 wins [Intro].                                     |
| Path sets are data                             | The Core, Allowed and Neutral path sets live in `scripts/reuse_boundary_paths.json`, so a recorded decision changes data and not code [R2.1, R2.2].                                              |
| Apps register through `zogo.apps` entry points | Cloud, Home and Status Desk each declare an entry point in their own `pyproject.toml`. The platform-foundation App_Loader (`platform_core.registry.loader`) reads it and registers the returned App_Definition. This spec writes no loader and no app uses `services/api/app_modules.py` [R1.15, R2.13]. |
| Identity keys | Every requester, approver and demo account is an Identity_Key (issuer, subject). The local test issuer is `zogo-local` [R1.6, R13.2]. |
| Underscore tool names | Tool names match `^[a-zA-Z0-9_-]{1,64}$` and use underscores. Permission names and rule identifiers stay dotted [R1.16]. |
| Per-app approval TTL | `ZOGO_APPROVAL_TTL_SECONDS_HOME` is 300 and `ZOGO_APPROVAL_TTL_SECONDS_CLOUD` is 900 in their own units [R10.3, R10.13]. |
| Z-003 has no silent fallback | If hosting cannot run one API instance per unit, Z-003 stays failed until the user changes the spec [R10.12]. |
| Evidence is stale after a code change          | A run is valid only while no path outside the Neutral_Path_Set changed since its `tested_commit_sha` [R21.6].                                                                                    |
| Hosted evidence is script-attested             | `verify_hosted.py` performs real requests, but its output cannot be proven by a reviewer. The design says so and the gate treats `deployed_sha` as operator-asserted [R13.9].                    |
| Floors are lower bounds, not coverage          | Minimum test counts stop empty or truncated suites. Coverage proof comes from registries (tenant tables, markers, adapter kinds), not from the counts [R20 table, R17.3].                        |

### Research summary

Nothing below was verified against a live service in this session. Items that depend on tool versions are compatibility probes recorded in `docs/compatibility.md` before any version is pinned. Content from external sources was paraphrased for compliance with licensing restrictions.

| Fact                                                                                                                                                                                   | Source                                                                                                                                                        | Design use                                                                                                                                |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| An installed Python distribution can advertise callables in a named entry-point group, and `importlib.metadata.entry_points(group=...)` lists them without importing the distribution. | [Python Packaging entry points specification](https://packaging.python.org/en/latest/specifications/entry-points/)                                            | Entry-point discovery (PF R8.17 to R8.21). The loader never builds an import path from configuration.                                             |
| uv workspaces take `members` and `exclude` globs, and all members share one lockfile.                                                                                                  | [uv workspaces](https://docs.astral.sh/uv/concepts/projects/workspaces/)                                                                                      | `domains/*` is one workspace glob, so a new app adds no line to the root `pyproject.toml`. The template directory is excluded.            |
| `git diff --name-status --no-renames` reports a rename as one deletion and one addition, and `git merge-base --is-ancestor A B` answers ancestry through its exit code.                | [git-diff](https://git-scm.com/docs/git-diff), [git-merge-base](https://git-scm.com/docs/git-merge-base)                                                      | The guard classifies both sides of a rename. The recorder and gate test ancestry without parsing log output.                              |
| GitHub-hosted runners ship with PostgreSQL preinstalled on Linux and Windows images, but the version and whether the service runs differ per image.                                    | [GitHub runner images](https://github.com/actions/runner-images)                                                                                              | Probe P1. CI sets up PostgreSQL 15 or later on the runner without Docker and records the version used.                                    |
| GitHub recommends pinning third-party actions to a full-length commit SHA.                                                                                                             | [Security hardening for GitHub Actions](https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions) | The pin check and the permission check [R9.7, R9.9].                                                                                      |
| Playwright's JSON reporter nests results under suites, specs and tests, and marks a test `flaky` when a retry passed.                                                                  | [Playwright reporters](https://playwright.dev/docs/test-reporters)                                                                                            | The recorder counts `flaky` as failed. CI sets `retries` to 0 anyway [R9.4].                                                              |
| Git on Windows can rewrite line endings on checkout, which changes file bytes and so changes any SHA-256 digest of a committed artifact.                                               | [gitattributes](https://git-scm.com/docs/gitattributes)                                                                                                       | `.gitattributes` marks `docs/evidence/` as binary so recorded digests survive a clean clone on Windows. Text comparisons normalise to LF. |

Compatibility probes (recorded in `docs/compatibility.md`, not assumed):

| Probe | Question                                                                                                            | If it fails                                                                                              |
| ----- | ------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| P1    | Does each runner image provide PostgreSQL 15 or later, and can CI start it with `pg_ctl` or the system service?     | CI installs a pinned PostgreSQL package from the runner's package manager before the tests.              |
| P2    | Does `uv sync` accept `members = ["domains/*"]` with `exclude = ["domains/_template"]` and a hyphenated directory?  | Use an explicit member list in one root line and record it as an `initial` Core_Change_Record.                        |
| P3    | Does `importlib.metadata.entry_points(group="zogo.apps")` see a workspace member installed by `uv sync` on Windows? | The loader reads `entry_points.txt` from the member's `*.dist-info` directory through the same API only. |
| P4    | Do `pnpm install --frozen-lockfile` and `pnpm -r build` accept `apps/*` as a workspace glob with a new member?      | List the member in `pnpm-workspace.yaml` as a recorded Core_Change_Record before the baseline.           |

## Architecture

### Layout

This spec adds or extends the paths below. Files marked (core) are written before the Status Desk baseline commit and count as Core_Path_Set files afterwards.

```text
scripts/                                  (core)
  zogo_release/                           # shared library, stdlib plus jsonschema and defusedxml
    exitcodes.py  gitutil.py  jsonio.py  thresholds.py  textnorm.py
    reuse/        paths.py  guard.py  records.py  lockdiff.py
    imports/      pyscan.py  tsscan.py  rules.py
    docs/         samples.py  manifest_ref.py  snapshots.py
    scaffold/     render.py  archive.py
    evidence/     schema.py  junit.py  playwright.py  transcript.py  recorder.py
                  gate.py  status.py  table.py  merge.py  tasks.py
    claims/       scan.py  rules.py  readme.py  runbooks.py
    hosting/      matrix.py  check.py
    hosted/       client.py  verify.py  scenario.py  provision_cli.py
    setup/        envfilter.py  fresh_clone.py
    security/     report.py
    tenancy/      registry_check.py
  check_reuse_boundary.py  check_import_boundaries.py  check_doc_samples.py
  generate_manifest_reference.py  new_app.py  build_template_archive.py
  run_contract_suites.py  fresh_clone_check.py  check_env_separation.py
  check_hosting_matrix.py  check_db_awake.py  rehearse_db_restore.py
  verify_hosted.py  record_evidence.py  merge_junit.py  check_junit.py
  release_gate.py  check_claims.py  build_security_report.py
  check_tenant_registry.py  run_demo_scenario.py  ci_setup_postgres.py
  validate_workspace.py                   # exists; extended by R1.7, R8.16, R25
  reuse_boundary_paths.json  import_boundary_rules.json
domains/_template/                        (core, allowed to change later) # App_Template
domains/status-desk/                      # Status Desk, see Components
apps/status-desk-web/
services/api/zogo/scripts/provision_demo.py    (core) # Demo_Provisioning
docs/
  setup-commands.json  compatibility.md  hosting-matrix.md  ci-action-pins.md
  guides/extension-authoring.md  reference/{manifest-schema.md,extension-contracts.md}
  deployment/{cloud,home,status_desk}.md  deployment/env/*.env.template
  demo/{cloud,home,status_desk}-{runbook.md,scenario.json}
  runbooks/database-paused.md  claims/banned-phrases.json  reuse/status-desk.md
  evidence/
    acceptance-table.json  RELEASE-STATUS.md  task-evidence.json
    schema/{evidence-entry,conformance-report,transcript,hosted-run,check-report,reuse-proof}.schema.json
    acceptance/<ID>.json (26)   artifacts/<ID>/<run_id>.<ext>   hosted/  hosting/  observability/  security/
    reuse-proof.json  model-gateway-live.json
.github/workflows/ci.yml  deploy.yml
.gitattributes                            # docs/evidence/** binary
tests/
  unit/release_tools/                     # property tests of the pure functions
  contract/                               # script tests, adapter suites, snapshots
  integration/                            # credential isolation, restart, idempotency, observability
  e2e/                                    # Playwright and demo reproducibility
```

The library depends only on the standard library, `jsonschema`, `defusedxml` and `PyYAML`. `fresh_clone_check.py`, `verify_hosted.py` and `provision_cli.py` also import the Redactor from the platform package so one redaction rule set exists [PF R11]. `release_gate.py`, `check_claims.py`, `check_import_boundaries.py` and `check_reuse_boundary.py` import no platform package, so a reviewer can run them after `uv sync` on a machine with no database.

### What is checked where

| Check                                            | Where it runs                                                  | Input                           | Output                                        | Requirements      |
| ------------------------------------------------ | -------------------------------------------------------------- | ------------------------------- | --------------------------------------------- | ----------------- |
| Core-edit guard                                  | `reuse-guard` job, release gate                                | git history, `reuse-proof.json` | `build/reuse-guard.json`                      | 2                 |
| Import-direction check                           | `backend` job, release gate                                    | source files                    | summary lines, Check_Report                   | 3                 |
| Doc samples and manifest reference               | `backend` job                                                  | `docs/guides/`, Manifest_Schema | `DOC_SAMPLE_FAIL` lines                       | 5                 |
| Template scaffold                                | `tests/contract`                                               | `domains/_template/`            | temporary clone                               | 6                 |
| Adapter contract suite                           | `contract` job                                                 | six adapter kinds               | `build/conformance-report.json`               | 7                 |
| Clean-clone setup                                | `fresh-clone-setup` job (Linux, Windows)                       | empty directory, PostgreSQL     | Transcript                                    | 8                 |
| Credential isolation                             | `integration` job, marker `z003`                               | PostgreSQL roles, storage       | JUnit                                         | 11                |
| Hosting facts                                    | preflight, release gate                                        | `docs/hosting-matrix.md`        | exit code                                     | 12                |
| Hosted verification                              | run by an operator against real URLs                           | HTTPS endpoints                 | `docs/evidence/hosted/*.json`                 | 13                |
| Restart and resume                               | `restart-resume` job (Linux, Windows)                          | API and worker processes        | JUnit                                         | 14                |
| Idempotency, injection, isolation, observability | `integration` job, markers `z007`, `injection`, `z002`, `z014` | test database                   | JUnit, `docs/evidence/observability/*.json`   | 15 to 18          |
| Security report                                  | `security` job                                                 | scanner output, JUnit           | `docs/evidence/security/security-report.json` | 19                |
| Evidence recording                               | `evidence` job                                                 | artifacts from the other jobs   | `docs/evidence/acceptance/*.json`             | 20                |
| Release gate                                     | `evidence` job, any reviewer                                   | evidence register, git history  | `build/release-gate-report.json`              | 21                |
| Claims check                                     | `frontend` job (bundles), release gate (sources)               | README, docs, specs, bundles    | `CLAIM_FAIL` lines                            | 23, 22.8 to 22.10 |

### Dependency direction

```mermaid
flowchart TD
    subgraph Evidence["docs/evidence/ (data)"]
        REG[acceptance/*.json]
        ART[artifacts/**]
        TBL[acceptance-table.json]
    end
    subgraph Lib["scripts/zogo_release (pure logic)"]
        PURE[classify, count, threshold, match functions]
        WRAP[process and network wrappers]
    end
    subgraph Tests["tests/"]
        PBT[unit/release_tools property tests]
        CT[contract script tests]
        IT[integration and e2e suites]
    end
    PURE --> WRAP
    PBT --> PURE
    CT --> WRAP
    IT -->|JUnit, JSON| ART
    ART -->|record_evidence.py| REG
    TBL --> REG
    REG -->|release_gate.py| GATE[release-gate-report.json]
    Lib -.->|never imports| APPS[domains/*, apps/*]
```

Scripts never import `domains/` or app code. The only link from scripts to application code is the platform Redactor and the Manifest_Schema (used by the doc-sample check and the scaffold test), both imported from packages and never from a domain.

### CI job graph

```mermaid
flowchart LR
    FE[frontend] --> EV[evidence]
    BE[backend] --> EV
    MG[migrations] --> EV
    IN[integration] --> EV
    CO[contract] --> EV
    SE[security] --> EV
    E2[e2e] --> EV
    RG[reuse-guard] --> EV
    FC["fresh-clone-setup (ubuntu, windows)"] --> EV
    RR["restart-resume (ubuntu, windows)"] --> EV
    EV --> RS[docs/evidence/RELEASE-STATUS.md on release branches]
```

All jobs run on every pull request and every push to the default branch [R9.1]. `evidence` depends on every other job through `needs` [R9.6].

### Settings added

These variables are read by the scripts and tests only. None is read by the API or the worker. Each is listed in `.env.example` with a comment [PF R2.1, PF R2.5].

| Variable                                          | Used by                                    | Default                     | Rule                                                                           |
| ------------------------------------------------- | ------------------------------------------ | --------------------------- | ------------------------------------------------------------------------------ |
| `ZOGO_FRESH_CLONE_DATABASE_URL`                   | `fresh_clone_check.py`                     | none                        | Required for that script. An empty target database is verified [R8.5]          |
| `ZOGO_FRESH_CLONE_MIGRATION_DATABASE_URL`         | `fresh_clone_check.py`                     | none                        | Required for that script [R8.4]                                                |
| `ZOGO_HOSTED_TOKEN`, `ZOGO_HOSTED_APPROVER_TOKEN` | `verify_hosted.py`, `run_demo_scenario.py` | none                        | Names only. Values come from the operator shell and are never printed [R13.11] |
| `ZOGO_LIVE_PROVIDER_TESTS`                        | contract suite                             | `0`                         | `1` enables the live subset [R7.7]                                             |
| `ZOGO_TEST_DATABASE_URL`                          | integration, contract, restart tests       | none                        | Tests fail naming it when unset [PF R14.10, R11.8]                             |
| `ZOGO_DEMO_NAMESPACE`                             | `provision_demo`                           | fixed UUID constant in code | Not a secret. Derives the demo tenant id                                       |

Thresholds are not environment variables. They live in `scripts/zogo_release/thresholds.py` and `docs/evidence/acceptance-table.json` so that a reviewer sees one value in the repository (accepted defaults, see Resolved Decisions).

The per-app approval TTL variables `ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}` and the global `ZOGO_APPROVAL_TTL_SECONDS` are read by the mission engine, not by these scripts. This spec only places them in the deployment templates and tests their effect [R10.3, R10.13].

### Design decisions

1. **One path-set file, three classes.** The guard classifies a path as `allowed`, `neutral` or `core`, checked in that order, and anything else as `unclassified`. The Neutral_Path_Set holds files that change over the life of a release (README, evidence, runbooks, `tasks.md` files) and are not application code. Neutral is checked before core because `.kiro/specs/*/tasks.md` lies below the core prefix `.kiro/specs/` [R2.1, R2.2, R2.17].
2. **Diff on both sides of a rename.** `--no-renames` makes a move out of `packages/` appear as a deletion in core [R2.1].
3. **Gate re-derives, never trusts.** The gate recomputes digests and counts from the artifact bytes and compares them with the recorded fields [R21.5].
4. **Evidence validity follows code, not time.** A run goes stale when code changes, not when a clock expires, except for hosted runs (7 days) and the restore rehearsal (90 days) whose subject is the outside world [R13.12, R12.11].
5. **Tests of the scripts are first-class.** Each script has a mutation test that proves it can fail, in the same way the adapter suite has non-conforming implementations [R2.11, R3.9, R7.9, R21.13, R23.11].
6. **No hand-edited evidence.** A review rule requires that a change to `docs/evidence/acceptance/` comes from the `evidence` job or a pull request that adds the matching artifact [R20.14].

## Components and Interfaces

All signatures are contracts, not implementation. Python is typed and checked with `mypy --strict` for the public functions of `scripts/zogo_release/` [PF R15.8].

### Shared conventions [Intro, R20.14]

```python
class Exit(IntEnum):
    OK = 0
    FAILED = 1
    USAGE = 2  # bad arguments, missing or malformed input; wins over FAILED


@dataclass(frozen=True)
class Finding:
    rule: str  # stable id, for example CORE_EDIT, UNCLASSIFIED, STALE
    path: str | None
    line: int | None
    message: str


def combine(codes: Iterable[Exit]) -> Exit: ...  # max by severity: USAGE > FAILED > OK
def write_json(
    path: Path, value: object
) -> None: ...  # sorted keys, UTF-8 without BOM, LF, trailing newline
def read_json(path: Path) -> object: ...  # raises MalformedInput -> Exit.USAGE
def normalise_text(s: str) -> str: ...  # CRLF to LF, NFC, used before every text comparison
```

`write_json` is the only JSON writer, so the same value always produces the same bytes on Windows and Linux. A Check_Report is `{"schema_version": 1, "tool": str, "checks": [{"id": str, "result": "passed" | "failed" | "skipped"}]}` and every `check_*` script accepts `--report <file>` [Glossary].

### Core-edit guard [R2]

```python
@dataclass(frozen=True)
class PathSets:
    core: tuple[str, ...]  # prefixes or exact files
    allowed: tuple[str, ...]  # templates with {slug} and {app_id}
    neutral: tuple[str, ...]
    core_carve_outs: tuple[
        str, ...
    ]  # prefixes inside core that are allowed, for example .kiro/specs/{slug}/


class PathClass(StrEnum):
    ALLOWED = "allowed"
    CORE = "core"
    NEUTRAL = "neutral"
    UNCLASSIFIED = "unclassified"


def normalise_path(raw: str) -> str: ...  # posix separators, no leading ./, rejects .. segments
def classify(path: str, sets: PathSets, app_id: str, slug: str) -> PathClass: ...
def changed_files(
    repo: Path, base: str, head: str, include_worktree: bool
) -> list[tuple[str, str]]: ...
def evaluate_guard(
    changes: Sequence[tuple[str, str]],
    sets: PathSets,
    records: Sequence[CoreChangeRecord],
    app_id: str,
    ranges: Mapping[int, set[str]],
) -> GuardResult: ...
```

**Classification order.** The function applies the first matching rule in this order, so overlaps resolve the same way every time:

1. `allowed` entries (after substituting `{app_id}` and `{slug}`) and `core_carve_outs` give `ALLOWED`.
2. `neutral` entries give `NEUTRAL`, so a Neutral_Path_Set path below a core prefix stays neutral.
3. `core` entries give `CORE`.
4. Anything else gives `UNCLASSIFIED`.

`slug` is the app id with underscores replaced by hyphens (`status_desk` becomes `status-desk`), used for `domains/{slug}/`, `apps/{slug}-web/` and `docs/reuse/{slug}.md`. `app_id` is used for `tests/*/{app_id}/` and `docs/demo/{app_id}-*`. This matches the requirement text for `status_desk` and lets the scaffold test run the guard for `scratch_app` [R6.4].

**Initial content of `scripts/reuse_boundary_paths.json`.**

| Class      | Entries                                                                                                                                                                                                                                                                                                                                                                                                                           |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `core`     | The Core_Path_Set of the requirements: `packages/`, `services/api/`, `workers/`, `migrations/`, `domains/cloud/`, `domains/home/`, `apps/cloud-web/`, `apps/home-web/`, `scripts/`, `.github/`, `pyproject.toml`, `package.json`, `pnpm-workspace.yaml`, `.env.example`, `docs/ACCEPTANCE-MATRIX.md`, `.kiro/specs/`.                                                                                                             |
| `allowed`  | The Allowed_Path_Set of [R2.2]: `domains/{slug}/`, `apps/{slug}-web/`, `tests/unit/{app_id}/`, `tests/integration/{app_id}/`, `tests/contract/{app_id}/`, `tests/e2e/{app_id}/`, `docs/reuse/{slug}.md`, `docs/deployment/{app_id}.md`, `docs/deployment/env/{app_id}.*`, `docs/demo/{app_id}-*`, `docs/evidence/reuse-proof.json`, `docs/evidence/acceptance/`, `docs/evidence/artifacts/`, `docs/guides/`, `docs/reference/`, `domains/_template/`. |
| carve-outs | `.kiro/specs/{slug}/` (the Status Desk spec, which the core set excludes and [R2.2] allows). |
| `neutral`  | The Neutral_Path_Set of [R2.17]: `README.md`, `TASKS.md`, `docs/evidence/`, `docs/hosting-matrix.md`, `docs/compatibility.md`, `docs/ci-action-pins.md`, `docs/DEPLOYMENT.md`, `docs/runbooks/`, `docs/security/`, `docs/claims/`, `docs/demo/cloud-*`, `docs/demo/home-*`, `docs/deployment/cloud.md`, `docs/deployment/home.md`, `.kiro/specs/*/tasks.md`. |

The lockfiles `pnpm-lock.yaml` and `uv.lock` are neither listed nor unclassified. They go through the lockfile rule below [R2.3].

**Lockfile rule** (`lockdiff.py`).

```python
def lockfile_change_ok(
    before: str, after: str, kind: Literal["pnpm", "uv"], app_slug: str, package: str
) -> LockVerdict: ...
```

The function applies two tests and both must pass [R2.3]:

1. `git diff -U0 <base> HEAD -- <file>` shows zero removed lines.
2. The structural diff of the parsed before and after documents only adds entries. For pnpm, an added key under `importers` is allowed only for `apps/<slug>-web`. For uv, an added `[[package]]` is allowed only for the app package or a package reachable from it and from no existing package. Any key that changes value is a violation. A parse failure gives exit 2.

A new third-party dependency that changes how an existing package resolves removes lines and so fails. Such a change needs a Core_Change_Record (see below). This is a known limit of the rule, stated in the guide.

**Core_Change_Record handling** (`records.py`) [R2.7 to R2.10].

```python
@dataclass(frozen=True)
class CoreChangeRecord:
    sha: str
    date: date
    reason: str  # 10 to 300 characters
    category: Literal["initial", "unrelated_to_third_app", "required_by_third_app"]
```

The `baselines` list defines segments. Segment 0 is empty by construction (the baseline is the parent of the first commit that adds the app). For `i >= 1`, segment `i` is the commit range `baselines[i-1].sha..baselines[i].sha`, and the tail segment is `baselines[-1].sha..HEAD`.

| Where a core file changed                 | Verdict                                                                                              |
| ----------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| Tail segment                              | Violation `CORE_EDIT`. A core edit after the last record is never accepted [R2.9].                   |
| Segment `i` with `unrelated_to_third_app` | Accepted, and printed as `CORE_ACCEPTED <range> <path>` so a reviewer sees it [R2.9].                |
| Segment `i` with `required_by_third_app`  | Accepted by the guard so that the output stays readable, and the gate fails Z-012 and DOD-09 [R2.8]. |
| Segment `i` with `initial`                | Invalid except at index 0. Schema error, exit 2.                                                     |

A fix to the platform after the baseline therefore costs one new record, which is the intended friction: each core edit is visible and dated.

**Algorithm.**

1. Load and validate `docs/evidence/reuse-proof.json`. Missing or malformed gives exit 2 [R2.6].
2. Verify `git cat-file -e <sha>^{commit}` for every record. A missing commit gives exit 2.
3. Verify that `scripts/check_reuse_boundary.py`, `scripts/check_import_boundaries.py` and `scripts/new_app.py` exist at `baselines[0].sha` with `git cat-file -e <sha>:<path>`. A missing script gives exit 2 and names it [R2.16].
4. List changes: `git diff --name-status --no-renames <baselines[0].sha> HEAD`, plus `git status --porcelain=v1 -z` for untracked and uncommitted files [R2.1].
5. Classify every path. For each core path, find the segment in which it changed (`git diff --name-only` per segment) and apply the table above.
6. Print one line per violation (`CORE_EDIT <status> <path>`, `UNCLASSIFIED <status> <path>`), one `NEUTRAL <status> <path>` line per neutral change [R2.17] and the summary of [R2.7]: total changed files and the count per Allowed_Path_Set entry.
7. Write `build/reuse-guard.json` with `exit_code`, `baseline_sha`, `head_sha`, `violations`, `changed_files` [R2.15].

Test-only options `--baseline-sha`, `--proof-file` and `--repo` let the scaffold and mutation tests run the guard in a temporary clone. The default run takes everything from `reuse-proof.json`.

### Import-boundary aggregate check [R3]

```python
@dataclass(frozen=True)
class ImportRule:
    id: str  # B1 .. B8
    languages: tuple[Literal["py", "ts"], ...]
    roots: tuple[str, ...]
    forbidden: tuple[str, ...]  # module prefixes or path patterns
    exceptions: Mapping[str, tuple[str, ...]]  # file -> modules that file may still import


def scan_python(
    source: str, path: str, rules: Sequence[ImportRule], domain_packages: frozenset[str]
) -> list[Finding]: ...
def scan_typescript(
    source: str, path: str, rules: Sequence[ImportRule], app_names: frozenset[str]
) -> list[Finding]: ...
def run_all(repo: Path, rules: Sequence[ImportRule]) -> ImportReport: ...
```

The rule table lives in `scripts/import_boundary_rules.json`. Each rule has a name that the summary prints.

| Rule | Scans                                                               | Fails when                                                                                                             | Source                           |
| ---- | ------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- | -------------------------------- |
| B1   | `.py` in `packages/`, `services/api/`, `workers/` | a file imports `domains`, or the top-level package of any directory under `domains/`, with no exception, including `services/api/app_modules.py` | R3.1, R3.12 |
| B1a  | `services/api/app_modules.py`, only WHEN the file exists | the checker prints `NOTE composition_root_present` and leaves the exit code unchanged; the file is transitional (PF R8.20), no unmigrated app exists, and B1 applies to it in full | R3.12 |
| B2   | `.ts`, `.tsx` in `packages/`                                        | an import specifier resolves under `apps/` or `domains/`                                                               | R3.3                             |
| B3   | `.ts`, `.tsx` in `apps/<app>/`                                      | a specifier resolves under another `apps/<other>/`, or names another app's package name                                | R3.4                             |
| B4   | `.py` in `domains/<d>/`                                             | a file imports a package defined in another `domains/<d2>/` (relative imports are resolved against the file path)      | R3.5                             |
| B5   | all `.py` outside `strands_adapter/`                                | imports `strands` or `strands_tools`; imports from `strands_adapter` or `model_gateway.providers` in the AR R1.3 roots | AR R1.2, R1.3                    |
| B6   | `.py` in `services/api/routes/`                                     | imports a SQLAlchemy session or engine                                                                                 | PF R6.2                          |
| B7   | the registry, agent runtime, model gateway and every `domains/<d>/` | a call to `eval`, `exec`, `importlib.import_module`, `__import__`, or an import of `subprocess`                        | PF R8.8, AR R1.5, CS R1.10, R1.9 |
| B8   | `.py` in `domains/<d>/`                                             | imports `strands`, `strands_tools`, `model_gateway.providers` or `subprocess`                                          | CS R1.4                          |

B1 builds its forbidden set at run time as `{"domains"} ∪ {top-level package names found under domains/*/}`. A new app is covered the moment its directory exists, with no rule edit. Cloud, Home and Status Desk are all discovered through `zogo.apps` entry points, so no file under `services/api/` has a reason to import them. B1a is a note and not an exception: an import of any of the three apps in `services/api/app_modules.py` is an `IMPORT_VIOLATION` under B1.

**Python scanner.** It parses with `ast.parse`, walks `Import` and `ImportFrom` nodes (including relative levels and imports inside functions and `try` blocks), and compares the first module segment. Comments, docstrings and string literals contain no nodes, so a mention is never a violation. A `SyntaxError` gives exit 2 with the path [R3.8].

**TypeScript scanner.** It uses a small tokenizer that skips line comments, block comments, string contents outside import positions, and template literals. It extracts specifiers from `import ... from`, `export ... from`, `import("...")`, `require("...")` and bare `import "..."`. A relative specifier is resolved with `posixpath.normpath` against the importing file. A bare specifier is compared with the package names read from each `apps/*/package.json`.

**Output.** One line per violation `IMPORT_VIOLATION <path>:<line> <module> rule=<id>`, one line per rule `RULE <id> files=<n> violations=<m>`, and on success `IMPORT_BOUNDARY_OK files=<count>` with a count above zero [R3.2, R3.6, R3.7]. The checker contains no call to `eval`, `exec`, `importlib.import_module` or `__import__` and no `subprocess` import, and a test parses its own source to assert that [R3.11].

### App registration through entry points [R1.9, R1.15, R1.17, R2.13]

Apps are discovered through the mechanism that platform-foundation defines (PF R8 criteria 17 to 21). This spec writes no loader. It consumes the loader and tests it.

| Part | Definition | Source |
| ---- | ---------- | ------ |
| App_Loader | `load_apps` in `platform_core.registry.loader`. It is the only module of the registry package that may call `importlib.metadata.entry_points`, and it reads only the allowlisted group `zogo.apps`. | PF R8.8, R8.17, R8.18 |
| Entry point | One per app, declared in the app's own `pyproject.toml`. Cloud: `cloud = "zogo_cloud.app:get_app"`. Status Desk: `status_desk = "zogo_status_desk.app:get_app"`. | CS R1.11; R1.15 |
| App_Definition | The object that `get_app()` returns: the App_Manifest and its module mapping (the Module_Allowlist of that app). Modules resolve only through that mapping. | PF R8.6, R8.8 |
| Failure | An entry point that fails to load, or returns an invalid App_Definition, makes the API and the Worker exit non-zero before they bind a port or claim a Dispatch_Record. The log names the distribution, the entry point and each validation error. | PF R8.21; CS R1.12; R1.17 |
| Per-app names | `ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`, the role `zogo_app_{app_id}` and the schema `app_{app_id}`, all from one function. A missing or invalid setting exits non-zero before a port is bound. | PF R9.5, R9.6, R9.10, R9.11 |
| Composition_Root | `services/api/app_modules.py` supplies no App_Definition. PF R8.20 keeps it only for apps that are not yet migrated, and none exists. | PF R8.20; R3.12 |

What this spec adds around the mechanism:

- The workspace globs `members = ["domains/*"]` with `domains/_template` excluded (uv) and `apps/*` (pnpm) are part of the baseline, so a new app edits neither root file [R2.18]. Probes P2, P3 and P4 check them.
- An integration test starts the API and the Worker with Cloud, Home and Status Desk installed, with `services/api/app_modules.py` supplying nothing, and asserts that each `app_id` is registered exactly once [R1.15, R2.13].
- A contract test uses the PF `reference_third` fixture distribution and a deliberately invalid App_Definition to assert the group allowlist, `duplicate_app_id` and the exit-before-port behaviour [R1.17].
- The import check (rule B7) and the PF static check (R8.8) keep dynamic imports out of the registry package and out of every domain package [R1.9].

The entry point is read from installed distribution metadata, so `uv sync` must install each workspace member. Probe P3 checks this on Windows.

### Status Desk app [R1, R4]

Status Desk is the smallest app that exercises every extension point: a read mission, a write mission with approval and read-back verification, its own schema and role, its own frontend, and a demo data provider.

```text
domains/status-desk/
  pyproject.toml            # entry point status_desk = "zogo_status_desk.app:get_app" in group zogo.apps
  manifest.yaml             # app_id status_desk, modules, storage_prefix status_desk/
  alembic.ini               # script_location domains/status-desk/migrations, own version table
  migrations/env.py  versions/0001_status_desk_schema.py
  zogo_status_desk/
    app.py                  # get_app() returns the App_Definition, explicit registry calls only
    manifest.py             # STATUS_DESK_MODULES, six names prefixed status_desk_
    settings.py             # StatusDeskSettings, names from app_env("status_desk", ...)
    tools/                  # components_list.py  notice_publish.py  notice_read_back.py
    policies.py             # rule for status_desk_notice_publish -> require_approval
    mission_types.py        # status_desk_review_components, status_desk_publish_notice
    agent.py                # one AgentDefinition, allowlist of the read tools
    verifiers.py            # notice_digest_matches
    repository.py           # TenantRepository subclasses
    routes.py  seed.py  demo_data.py
    provider.py             # StatusProvider protocol and LocalTableStatusProvider
apps/status-desk-web/       # Vite app composed from packages/ui and packages/contracts
```

| Registration                    | Definition                                                                                                                                                       | Requirement |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| `status_desk_components_list`   | Sensitivity `read`, `idempotent_safe` true, permission `status_desk.components.read`. | R1.3 |
| `status_desk_notice_publish`    | `write_capable` true, `idempotent_safe` false, `db_writing` `app_status_desk`, permission `status_desk.notice.publish`. The policy rule returns `require_approval` with `allow_self_approval` false. Runs only in the ActionExecutor, with a FencedTxFactory. | R1.4 |
| `status_desk_notice_read_back`  | Sensitivity `read`. Used only by the verifier. | R1.5 |
| `status_desk_review_components` | Read Mission_Type. Tools: the list tool only.                                                                                                                    | R1.2        |
| `status_desk_publish_notice`    | Write Mission_Type. Plan: `draft`, `publish` (needs approval), `verify`. Verification_Rule `notice_digest_matches` with `required` true.                         | R1.2, R1.5  |

The Action_Summary of a publish proposal carries `body_sha256`. The `status_desk_notice_read_back` tool returns the stored body. The verifier recomputes the SHA-256 and compares it with the approved `body_sha256`, never with model text [ME R18].

**Provider seam.** Publishing goes through a `StatusProvider` protocol with `publish(notice, idempotency_key)` and `read(notice_id)`. The default `LocalTableStatusProvider` writes `app_status_desk.notice` through `ToolContext.fenced_tx_factory`, so a stale Worker cannot commit the row. The table has a unique constraint on (`tenant_id`, `idempotency_key`), so a repeated call returns the existing row. Tests wrap the provider in a counting provider, and the restart tests count rows. The same seam gives the third app a real provider for the idempotency and unresolved-intent tests without a network service.

**Write path.** `status_desk_notice_publish` is registered with `db_writing` equal to `app_status_desk` (mission-engine R27). Only the ActionExecutor runs it, after the Action_Intent commit and a valid Approval, and it receives the FencedTxFactory in `ToolContext.fenced_tx_factory`. The tool never stores, logs or serialises the factory. The two read tools are registered without `db_writing` and receive `None`.

**Tables.** Both carry `tenant_id` and `app_id`, forced RLS with the policy on `zogo.tenant_id`, and fixed seed UUIDs.

```text
app_status_desk.component(component_id uuid PK, tenant_id, app_id, name text, status text CHECK in operational/degraded/outage, updated_at)
app_status_desk.notice(notice_id uuid PK, tenant_id, app_id, mission_id uuid, idempotency_key text, title text, body text,
                       body_sha256 text, published_at, UNIQUE (tenant_id, idempotency_key))
```

**Migration** [R4.1 to R4.5, R4.12].

- `alembic.ini` sets `script_location = domains/status-desk/migrations` and the version table `alembic_version_status_desk` in the schema `app_status_desk`. `env.py` runs `CREATE SCHEMA IF NOT EXISTS app_status_desk` before it configures the Alembic context, because Alembic creates the version table before it runs the first revision.
- `0001` creates the schema, the role `zogo_app_status_desk`, the tables, forced RLS, and the grants. The password comes from `ZOGO_APP_ROLE_PASSWORD_STATUS_DESK`. The revision passes it as a bound parameter into `set_config('zogo.role_password', :pw, true)` and a server-side `DO` block reads `current_setting` into `format('%L')`. The file contains no literal and statement logging never sees a client-side string with the secret [R4.6, PF R14.5].
- Grants copy the Cloud and Home pattern: `USAGE` and DML on its schema, `SELECT` on `platform.app_installation`, nothing on `app_cloud` or `app_home`. `zogo_app_cloud` and `zogo_app_home` hold nothing on `app_status_desk` [R4.7, R4.8].
- The root `alembic heads` output is unchanged by this migration, and the guard classifies all of `domains/status-desk/migrations/` as allowed [R4.2, R4.3].
- `test_migration_scope.py` dumps every other schema before and after the Status Desk upgrade and asserts a zero-line difference [R4.12].

**Seed.** `python -m zogo_status_desk.seed` inserts fixed-UUID components and one tenant installation for the seeded tenants. It exits non-zero without writing when `ZOGO_ENV` is `staging` or `production`. A second run leaves every row count unchanged [R1.13].

**Frontend.** `apps/status-desk-web/` builds alone with the other app directories absent. It uses the shared Shell, `packages/contracts` types and the same loading, empty, error and success states [R1.11, PF R17].

### Extension authoring guide and doc-tests [R5]

`docs/guides/extension-authoring.md` follows the order of [R5.1]. Code blocks use the info string `zogo-sample:<kind>`.

```python
@dataclass(frozen=True)
class Sample:
    kind: Literal["manifest", "python", "typescript", "shell"]
    path: str
    line: int  # line of the opening fence
    text: str


def extract_samples(markdown: str, path: str) -> list[Sample]: ...  # raises UnknownSampleKind
def check_manifest(sample: Sample) -> list[Finding]: ...  # Manifest_Schema.model_validate
def check_python(
    sample: Sample,
) -> list[Finding]: ...  # compile(), then mypy --strict on a temp file
def check_typescript(sample: Sample) -> list[Finding]: ...  # tsc --noEmit under the repo tsconfig
def check_shell(sample: Sample) -> list[Finding]: ...  # first word in {uv, pnpm, python, git}
```

- The extractor reads fenced blocks with a line scanner that tracks fence length, so a longer outer fence can contain a shorter inner one. An info string that starts with `zogo-sample` and names any other kind raises `UnknownSampleKind`, exit 2 [R5.5].
- Failures print `DOC_SAMPLE_FAIL <path>:<line> <kind>` and the validator message, exit 1 [R5.4].
- The `zogo-sample:manifest` block must equal the manifest that `scripts/new_app.py --app-id sample_app` writes, compared after `normalise_text`. A difference prints `DOC_SAMPLE_DRIFT` [R5.6].
- `generate_manifest_reference.py` walks the Pydantic model fields in declaration order and writes `docs/reference/manifest-schema.md` with type, required flag, constraint and an example. The CI step regenerates it and fails on a non-empty `git diff --exit-code` [R5.7].
- `docs/reference/extension-contracts.md` lists each public interface with its `CONTRACT_VERSIONS` value, module path and defining requirement [R5.8].
- `tests/contract/snapshots/interfaces.json` stores each interface method signature as text produced by `inspect.signature` and `typing.get_type_hints` rendering. `test_interface_snapshots.py` fails when a signature differs and the matching `CONTRACT_VERSIONS` value is unchanged [R5.9].
- `test_guide_matches_status_desk.py` extracts the paths from the section "Worked example: Status Desk" and asserts that each exists [R5.11].

### App template and scaffolder [R6]

`domains/_template/` holds one manifest, one read tool, one policy rule file, one Mission_Type, one verifier, one migration directory, one test directory, one frontend skeleton and one `pyproject.toml` that declares the `zogo.apps` entry point `{{app_id}} = "{{package_name}}.app:get_app"`, with the placeholders `{{app_id}}`, `{{app_title}}`, `{{package_name}}`. It has a `TEMPLATE_VERSION` file and no secret [R6.1, R6.9].

```python
APP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")


def render_template(template_dir: Path, out_dir: Path, app_id: str, title: str) -> list[Path]: ...
def build_archive(files: Mapping[str, bytes], version: str) -> bytes: ...  # deterministic zip
```

- `new_app.py` validates `--app-id`, refuses an `--out` that exists and is not empty, renders the template into a temporary directory, checks that no `{{` remains, then moves it into place. On a bad id or a non-empty target it writes nothing and exits 2 [R6.2, R6.3].
- The archive uses sorted member names, a fixed timestamp of 1980-01-01, fixed external attributes and `ZIP_DEFLATED` at a fixed level, so two builds from one commit have the same SHA-256 [R6.6, R6.7]. The `.sha256` file holds the digest. The guide states that publication is manual and the gate never treats the template as published [R6.8].
- `test_template_scaffold.py` scaffolds `scratch_app` into a temporary clone, validates its manifest, runs its tests (zero failed, zero skipped), runs the import check and runs the guard with `--baseline-sha` set to the clone's HEAD before the scaffold [R6.4]. It also asserts that `GET /api/v1/apps` never lists a placeholder id [R6.10]. Template tests use the app's own Alembic file only when `ZOGO_TEST_DATABASE_URL` is set, otherwise the template test collection fails naming the variable.
- `docs/reuse/status-desk.md` records the scaffold command, the commit that added the scaffold output and the list of files the Status Desk authors changed afterwards [R6.5].

### Adapter contract suite and conformance report [R7]

```text
tests/contract/
  conftest.py                  # IMPLS registry: kind -> [ImplSpec(id, factory, mode, harness)]
  cases/                       # one module per kind: auth.py storage.py model_gateway.py git_provider.py device_action.py evidence_source.py
  test_<kind>_contract.py      # parametrised over IMPLS[kind] x CASES[kind]
  test_cross_impl_equivalence.py
  nonconforming/               # one deliberately broken implementation per kind
  test_suite_can_fail.py
  status_desk/                 # registers extra implementations without touching the shared lists
```

```python
@dataclass(frozen=True)
class ImplSpec:
    kind: AdapterKind
    impl_id: str
    mode: Literal["stub", "live"]
    make: Callable[[Harness], object]


@dataclass(frozen=True)
class Case:
    name: str
    run: Callable[[object, Harness], Normalized]  # returns result fields or a documented error code
```

Every kind runs eight common case names. A kind whose interface does not define one of them replaces it with a kind-specific case so each list has at least eight [R7.3].

| Common case           | Meaning                                                                                         |
| --------------------- | ----------------------------------------------------------------------------------------------- |
| `success`             | Valid request returns the documented fields.                                                    |
| `credential_rejected` | The provider (stub) rejects the credential. The adapter raises the documented error code.       |
| `timeout`             | The stub delays past the adapter timeout. The adapter raises the documented timeout code.       |
| `not_found`           | Missing object, repository, device or evidence returns the documented code.                     |
| `malformed_response`  | The stub returns an invalid body. The adapter raises the documented code and no partial result. |
| `repeat_same_key`     | Two requests with one idempotency key give one effect (read kinds: identical result).           |
| `scope_isolation`     | A request for another tenant or app is refused or returns not-found.                            |
| `no_secret_in_output` | A canary credential never appears in a raised error text or log record.                         |

| Kind              | Implementations (at least two)                                               | Kind-specific cases                                                                                 |
| ----------------- | ---------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `auth`            | `OIDC_Adapter` with a local JWKS server, `Local_Test_Auth`                   | expired token, wrong audience, wrong issuer, disallowed algorithm, tampered signature (PF R3.9 set) |
| `storage`         | S3-compatible adapter with a local S3-compatible stub server, in-memory fake | key traversal rejected, signed URL bounds, checksum equals SHA-256                                  |
| `model_gateway`   | `fake`, `fireworks` and `openai_compatible` against Stub_Provider_Servers    | usage accounting, rate-limit mapping, 5xx mapping to `agent_model_unavailable`                      |
| `git_provider`    | Stub_Provider_Server implementation, in-memory fake                          | only `GET` and `HEAD` requests reach the stub, commit pinned reads                                  |
| `device_action`   | `simulator`, conforming fake `contract_fake`                                 | capability discovery, `read_state` after `execute`, unknown device                                  |
| `evidence_source` | document-ingestion source, in-memory fake                                    | checksum and locator present, oversize input rejected                                               |

**Cross-implementation equivalence.** Each case returns a `Normalized` value: the result fields, or the error code compared by value [R7.6]. `test_cross_impl_equivalence.py` groups results by (kind, case) and asserts that all implementations of the kind produce equal values. Case expectations are declared once per case and not per implementation, so a case cannot exist for only one implementation [R7.2].

**Report.** Each test records `adapter_kind`, `implementation_id` and `mode` through `record_property`. `run_contract_suites.py` runs pytest with `--junitxml`, groups the testcases by those properties, writes the Conformance_Report, prints one summary line per pair and exits 0 only when every case passed [R7.4, R7.5]. It exits 1 and names the kind when a kind has fewer than two implementations or fewer than eight distinct cases [R7.8]. For the evidence count the recorder uses the sum of `cases_total` over rows, so the 48-test floor of Z-013 is a lower bound on at least 96 results.

**Live subset.** With `ZOGO_LIVE_PROVIDER_TESTS=1` and credentials set, at most six requests per provider run, rows carry `mode: live`, and results go to `docs/evidence/model-gateway-live.json` [R7.7, AR R19.3]. Otherwise the live cases skip with a reason beginning `zogo-live-skip:`. That prefix is the only skip the recorder and `check_junit.py` accept [R9.3, R20.6]. The `claim_level` of the Z-013 run is `contract_level` unless the live file has two distinct `provider_id` values with all cases passed, then `live_level` [R7.10, R23.7].

**Suite can fail.** `tests/contract/nonconforming/` holds one broken implementation per kind. `test_suite_can_fail.py` runs the case list against each and asserts at least one failed case [R7.9]. Stub-mode adapters run under the socket guard fixture of AR R7.9, which allows only `127.0.0.1` and `::1` [R7.11]. Status Desk adapters register through the same parametrised fixture from `tests/contract/status_desk/` and edit no shared list [R7.12].

### Fresh-clone setup [R8]

`docs/setup-commands.json` is the one source of the setup steps.

```json
{
  "schema_version": 1,
  "steps": [
    { "step_id": "install_js", "command": "pnpm install --frozen-lockfile" },
    { "step_id": "install_py", "command": "uv sync --frozen" },
    {
      "step_id": "configure_env",
      "command": "cp .env.example .env",
      "windows_command": "copy .env.example .env"
    },
    { "step_id": "migrate", "command": "uv run alembic upgrade head" },
    { "step_id": "seed", "command": "uv run python -m zogo.scripts.seed" },
    { "step_id": "test_unit", "command": "uv run pytest tests/unit -q" },
    { "step_id": "build_web", "command": "pnpm -r build" },
    {
      "step_id": "start_api",
      "command": "uv run uvicorn zogo_api.main:app --port 8000",
      "long_running": true
    }
  ]
}
```

`test_readme_setup.py` extracts the fenced commands of the README section "Local setup" and asserts they equal the file in order, accepting `windows_command` for the copy step [R8.2]. Status Desk adds no step, because `uv sync` and `pnpm install` cover every workspace member.

```python
def filter_environment(
    env: Mapping[str, str], home: Path, lister: Callable[[str], set[str]], platform: str
) -> dict[str, str]: ...
def runner_steps(setup: SetupFile, platform: str) -> list[Step]: ...
```

`filter_environment` keeps only `PATH`, `SYSTEMROOT`, `TEMP`, `TMP`, `HOME`, `USERPROFILE`, `LANG`, `ZOGO_FRESH_CLONE_DATABASE_URL` and `ZOGO_FRESH_CLONE_MIGRATION_DATABASE_URL`, sets `HOME` and `USERPROFILE` to a new empty directory, and removes every `PATH` entry whose directory lists an executable named `docker`, `docker-compose`, `podman` or `kubectl`. On Windows the executable test also tries the `PATHEXT` extensions. The `lister` argument is injected, so the property test needs no file system [R8.4].

**Runner behaviour** [R8.3 to R8.11].

1. Verify the work directory is absent or empty. Otherwise exit 2.
2. `git clone <source>` into it and check out the commit under test.
3. Run each step with the filtered environment, `--step-timeout-seconds` (default 900) and a total budget of `--total-timeout-seconds` (default 1800). A timeout or non-zero exit marks the step `failed`, stops, writes the Transcript and exits 1.
4. `configure_env` copies `.env.example` to `.env`, then replaces only the database variables with values derived from the two `ZOGO_FRESH_CLONE_*` variables. Before `migrate`, a `psql -tAc` query counts tables in `platform`, `app_cloud`, `app_home` and `app_status_desk`. A non-zero count exits 2 [R8.5].
5. `start_api` starts the process, polls `GET /api/v1/health` every second, records success on HTTP 200 within 30 seconds, then stops the process tree (`taskkill /PID <pid> /T /F` on Windows, `killpg` on Linux) before the script exits [R8.6].
6. Every output line passes through the Redactor before it is stored. Only the last 200 lines per step are kept. `docker_on_path` is recorded as `false`, and the script refuses to run any command whose first word is `docker`, `docker-compose`, `podman` or `kubectl` [R8.9 to R8.11].

CI runs the script on `ubuntu-latest` and `windows-latest` against PostgreSQL 15 or later installed on the runner, uploads each Transcript for 30 days and fails on either exit [R8.12]. The recorder creates Z-001 runs with environment `ci_linux` and `ci_windows`, and a Transcript from a developer machine becomes an `environment: local` run [R8.13, R8.14]. `test_fresh_clone_negative.py` covers a stale `uv.lock` (exit 1, step `install_py`) and a non-empty work directory (exit 2) [R8.15].

### CI workflow set [R9]

Two workflow files. `ci.yml` holds the eleven jobs of [R9.1]. `deploy.yml` holds one job per Deployment_Unit.

| Job                 | Steps (summary)                                                                                                                                                       | Pass criteria beyond exit 0                                                                |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `frontend`          | install, lint, `tsc --noEmit`, Vitest, build each app in a temporary copy without the others, claims check with `--bundles`                                           | at least one Vitest test per app [R9.1, R10.6]                                             |
| `backend`           | `uv sync --frozen`, ruff, `mypy --strict` on public interfaces, unit tests, import check, doc samples, regenerate manifest reference with zero diff, `check_junit.py` | zero tests executed fails [R9.3]                                                           |
| `migrations`        | root and Status Desk Alembic: upgrade, downgrade, upgrade, `heads`, schema dump diff                                                                                  | one head per configuration, zero-line diff [PF R14.3, R14.4]                               |
| `integration`       | `uv run pytest tests/integration` with `ZOGO_TEST_DATABASE_URL`                                                                                                       | zero skipped                                                                               |
| `contract`          | `run_contract_suites.py`, then schema validation of the report                                                                                                        | report valid                                                                               |
| `security`          | Scan_Job [PF R15], `build_security_report.py`                                                                                                                         | exit 0                                                                                     |
| `e2e`               | Playwright with `retries: 0`, Local_Test_Auth, `fake` model profile                                                                                                   | zero skipped, zero flaky; every Evidence_Run labelled `simulated_model: true` [R9.4, R9.5] |
| `reuse-guard`       | checkout with `fetch-depth: 0`, `check_reuse_boundary.py`                                                                                                             | exit 0 [R2.14]                                                                             |
| `fresh-clone-setup` | matrix of two runners, PostgreSQL setup, `fresh_clone_check.py`                                                                                                       | exit 0 on both                                                                             |
| `restart-resume`    | matrix of two runners, PostgreSQL setup, `pytest -m z004`                                                                                                             | exit 0, zero skipped                                                                       |
| `evidence`          | download artifacts, `merge_junit.py`, `record_evidence.py` per Acceptance_ID, `release_gate.py`                                                                       | gate exit 0 on a release branch                                                            |

**Rules for every job.**

- PostgreSQL is a host-installed server set up by `scripts/ci_setup_postgres.py`, which works the same on both runners: it finds or installs PostgreSQL 15 or later, starts it, creates the test database and the roles, and writes `ZOGO_TEST_DATABASE_URL` to the job environment. No Docker service container and no Docker-based action is used [R9.2, PF R15.9].
- Each test job writes `build/junit/<job>.xml` and uploads it for 30 days [R9.12].
- `check_junit.py <files> [--allow-skip-prefix zogo-live-skip:]` fails on zero testcases or on any skip whose message lacks the allowed prefix, and prints the skipped test names [R9.3].
- Workflow level `permissions: contents: read`. Only the `evidence` job on release branches adds `contents: write`, and that job never runs for a fork pull request [R9.9].
- Every third-party `uses:` is pinned to a 40-character commit SHA. A person records each pin with its version, source URL, name and date in `docs/ci-action-pins.md`; this design invents no SHA [R9.7, R9.13].
- Test discovery is by directory and marker. No workflow names a Status Desk file, so adding the app changes no line under `.github/` [R9.8].
- No workflow contains a secret value. Secrets are read by name from the CI secret store [R9.10].
- A contract test compares the commands in the `frontend` and `backend` rows with the Validate section of `docs/DEVELOPMENT-WORKFLOW.md` [R9.11].
- `evidence` runs on every push and pull request. On non-release branches `continue-on-error` is true, so the report is visible but does not block a pull request. On `release/*` branches a gate failure fails the workflow [R9.1, R9.6].
- `deploy.yml` has one job per Deployment_Unit (`cloud`, `home`) and no `needs` edge between the frontend jobs of different apps [R10.7]. Status Desk has a deployment document but no deploy job, because its deployment is not an acceptance item and a job would add a line under `.github/` [R9.8].

### Deployment units and env separation [R10]

| Unit          | Frontend project  | API service                        | Worker                             | Database variable               | Storage variables                                                            | Approval TTL variable                                  |
| ------------- | ----------------- | ---------------------------------- | ---------------------------------- | ------------------------------- | ---------------------------------------------------------------------------- | ------------------------------------------------------ |
| `cloud`       | `cloud-web`       | one instance serving `cloud`       | one instance                       | `ZOGO_DATABASE_URL_CLOUD`       | `ZOGO_STORAGE_ACCESS_KEY_CLOUD`, `ZOGO_STORAGE_SECRET_KEY_CLOUD`             | `ZOGO_APPROVAL_TTL_SECONDS_CLOUD` = 900                |
| `home`        | `home-web`        | one instance serving `home`        | one instance                       | `ZOGO_DATABASE_URL_HOME`        | `ZOGO_STORAGE_ACCESS_KEY_HOME`, `ZOGO_STORAGE_SECRET_KEY_HOME`               | `ZOGO_APPROVAL_TTL_SECONDS_HOME` = 300                 |
| `status_desk` | `status-desk-web` | one instance serving `status_desk` | none deployed (local and test only) | `ZOGO_DATABASE_URL_STATUS_DESK` | `ZOGO_STORAGE_ACCESS_KEY_STATUS_DESK`, `ZOGO_STORAGE_SECRET_KEY_STATUS_DESK` | none; uses `ZOGO_APPROVAL_TTL_SECONDS` (default 900)   |

Each unit runs the same code with different environment. One shared platform database URL (`ZOGO_DATABASE_URL`, the platform role) is allowed in every unit, because identity lookup and installations live in `platform`. This is a stated exception to "own credentials only": the platform role has no privilege on any `app_*` schema [PF R9.2].

**Z-003 fallback [R10.12].** The topology above is the requirement. If hosting cannot run one API instance per unit with only that app's credentials, Z-003 stays `failed`, the gate reports it, and nothing in this spec, a script or a task downgrades it. Only the user changes the topology, through a spec change under `docs/DEVELOPMENT-WORKFLOW.md` "Change management".

**Approval time-to-live [R10.3, R10.13].** Each unit sets only its own override, so `home` runs at 300 seconds and `cloud` at 900 seconds even when both units share one database. The test `tests/integration/test_approval_ttl_per_app.py` (marker `z003`) sets both overrides and asserts the Effective_Approval_TTL of `home`, `cloud` and `status_desk`, and that a Home proposal never carries an `approval_ttl_seconds` above 300.

```python
@dataclass(frozen=True)
class EnvTemplate:
    app_id: str
    kind: Literal["api", "frontend"]
    path: str
    variables: Mapping[str, str]  # name -> placeholder


def check_env_separation(
    templates: Sequence[EnvTemplate], apps: Sequence[str]
) -> list[Finding]: ...
```

The check reports `ENV_CROSS_APP <path> <variable>` when a template of one app holds a database, storage, secret or approval TTL variable whose suffix is another app's id, `ENV_DUPLICATE_SECRET <path> <variable>` when two templates hold the same secret name with the same placeholder, and `ENV_FRONTEND_NAME <path> <variable>` when a frontend variable lacks the `VITE_` prefix or matches `SECRET`, `PASSWORD`, `PRIVATE`, `SERVICE_ROLE` or `DATABASE_URL` [R10.4, R10.5]. A shared platform variable has no app suffix and is never cross-app.

`docs/deployment/<app_id>.md` lists project names, variable names, secret names, the health path, the deployment order of `docs/DEPLOYMENT.md` and the statement that deploying one app does not require redeploying another [R10.1, R10.7]. `docs/DEPLOYMENT.md` names a provider as selected only when `docs/hosting-matrix.md` has a dated row for it [R10.10].

### Credential-separation tests [R11]

`tests/integration/test_credential_isolation.py` (marker `z003`) connects with each of the three app role URLs.

1. For each role and each foreign schema it enumerates tables from `information_schema.tables` at run time, fails when the count is zero, and asserts SQLSTATE `42501` for `SELECT`, `INSERT`, `UPDATE`, `DELETE` and `TRUNCATE` [R11.2, R11.3].
2. As any app role it asserts that `UPDATE` and `DELETE` on `platform.audit_event` fail with `42501` and that `platform.tenant` returns only the row allowed by the transaction-local setting [R11.4].
3. It sets a canary in each credential variable and asserts zero occurrences in pytest output, JUnit XML and logs [R11.7].
4. When `ZOGO_TEST_DATABASE_URL` is unset it fails with a message naming the variable and is never skipped [R11.8].

`test_storage_isolation.py` writes an object under `home/<tenant_id>/probe.txt` with Home credentials, then reads, lists and deletes it with Cloud credentials and asserts a denial each time, and repeats the mirrored case. Where the provider has no prefix-scoped credentials, the same cases run against the adapter prefix guard of PF R13 and the evidence field `storage_isolation_level` becomes `adapter_prefix_only`. The README "Limitations" section repeats the value [R11.5, R11.6, R11.9].

### Hosting facts and free-tier handling [R12]

`docs/hosting-matrix.md` keeps its Markdown form. It gains two tables.

**Component table.** One row per selected component with the columns of [R12.1]: `component`, `provider`, `plan`, `verified_on`, `source_url`, `quota_summary`, `sleep_or_pause_behaviour`, `worker_support`, `runtime_version`, `cost_risk`, `acknowledged_by`, `fallback` and `verified_by` [R12.14]. A row whose `provider` cell reads `(unselected)` is a candidate and is not checked.

**Provider facts table.** One row per fact with the columns `provider`, `fact_key`, `value`, `verified_on`, `source_url`, `verified_by`. Required keys when Supabase is selected: `pause_threshold_days` (reported as about 7) and `active_free_projects` (reported as 2). Required when a database pauses: `keepalive_job`, `keepalive_interval_hours`, `keepalive_terms_ok`. Each fact has its own date, which satisfies the per-figure dates of [R12.4] and [R12.7].

```python
@dataclass(frozen=True)
class HostingRow: ...  # one field per column, dates parsed to datetime.date


def parse_matrix(markdown: str) -> HostingMatrix: ...  # raises MatrixParseError -> exit 2
def check_matrix(
    m: HostingMatrix, today: date, max_age_days: int, requires_python: tuple[int, int]
) -> list[Finding]: ...
```

`check_hosting_matrix.py --max-age-days 30` reports these codes [R12.3 to R12.7]:

| Code                    | Condition                                                                                   |
| ----------------------- | ------------------------------------------------------------------------------------------- |
| `HOSTING_FIELD_MISSING` | a selected row or provider fact lacks `verified_on`, `verified_by` or an `https://` `source_url`                            |
| `HOSTING_STALE`         | `today - verified_on` is greater than the maximum age in days                               |
| `HOSTING_FUTURE`        | `verified_on` is after `today`                                                              |
| `HOSTING_RUNTIME_LOW`   | an API or worker `runtime_version` is below the `requires-python` lower bound or below 3.10 |
| `HOSTING_UNCAPPED`      | `cost_risk` is `uncapped` and `acknowledged_by` lacks a name and an ISO date                |
| `HOSTING_FACT_MISSING`  | a required provider fact is absent or undated                                               |
| `HOSTING_KEEPALIVE`     | `keepalive_interval_hours` is greater than half of `pause_threshold_days` times 24          |

The age boundary is inclusive: a row verified exactly 30 days ago passes, 31 days fails. The check exits 2 when the matrix cannot be parsed. `docs/runbooks/database-paused.md` holds the restore steps, the expected restore minutes, `check_db_awake.py` (exit 0 when `SELECT 1` answers within 2 seconds) and the readiness URL [R12.8]. `rehearse_db_restore.py --target <empty url>` runs `pg_dump` against the demo database copy, `pg_restore` into the target, the four Alembic upgrades, a readiness check and a row-count comparison, writes `docs/evidence/hosting/restore-rehearsal.json` and exits 0 only on equal counts and HTTP 200 [R12.10, R12.11]. `test_degraded_dependencies.py` stops the database and makes the model stub return 503 and asserts the 503 readiness body, the `role="alert"` element with the Correlation_ID, the `agent_model_unavailable` mission failure and zero stack traces [R12.12].

### Demo provisioning [R13.1 to R13.2]

Hosted environments cannot run the Seed_Script [PF R14.8, R14.13]. Demo data therefore comes from a separate command that is generic over apps and creates every Tenant through the Tenant_Factory.

```text
uv run python -m zogo.scripts.provision_demo --app <app_id> --confirm-demo-tenant <tenant_id> --member issuer=<issuer>,subject=<subject>,role=<role> [--member ...] [--tenant-name <text>]
uv run python -m zogo.scripts.provision_demo --app <app_id> --print-tenant-id
```

```python
@dataclass(frozen=True)
class MemberArg:
    issuer: str
    subject: str
    role: Role


def parse_member(
    raw: str,
) -> (
    MemberArg
): ...  # exit 2 on a missing key, a comma inside a value, or a role outside the four roles
def demo_tenant_id(namespace: UUID, app_id: str) -> UUID: ...  # uuid5, same in every environment
def plan_provision(existing: ExistingState, args: ProvisionArgs) -> ProvisionPlan: ...  # pure


class DemoDataProvider(Protocol):
    app_id: str

    def provision(self, ctx: RequestContext, tx: Transaction) -> ProvisionSummary: ...  # idempotent
```

The provider is the module `<app_id>_demo_data` of the App_Definition module mapping. The command resolves it only through the Module_Allowlist and imports nothing by name.

Behaviour:

1. Exit 2 when `ZOGO_ENV` is `local` or `test`, when `--confirm-demo-tenant` is missing or differs from `demo_tenant_id(...)`, when a `--member` value is malformed, or when a member has the issuer `zogo-local` and `ZOGO_ENV` is `staging` or `production`.
2. Open one transaction through the platform service layer, so Audit_Events use the same path as PF R5.12. Create the Tenant through `create_tenant` in `platform_core.tenants` (the Tenant_Factory) with `is_demo` equal to true. The factory leaves an existing row with the same id unchanged [PF R14.12]. If the existing row has `is_demo` equal to false, exit 1 with `not_a_demo_tenant` and write nothing.
3. Install only the named app for that tenant.
4. Upsert each membership by Identity_Key (issuer and subject). Each new membership or role change writes one Audit_Event [R13.2].
5. Call the app's `DemoDataProvider`. Cloud loads its seeded scenario [CS R19], Home loads one scenario with the Simulator [HS R4], Status Desk loads its seed rows.
6. Commit. A second run with the same arguments changes no row count (Property 15).

The id is derived rather than typed so that two operators produce the same tenant, and the confirmation flag still forces the operator to read the target. The command never touches a tenant that is not marked as a demo tenant.

**Dependency (resolved).** PF R14.11 to R14.13 supply `platform.tenant.is_demo` (boolean, NOT NULL, default false) and the Tenant_Factory, which sets `is_demo` to false when the value is omitted. This spec adds no migration and no tenant-creation code.

### Hosted verification [R13.3 to R13.14]

```python
@dataclass(frozen=True)
class HostedArgs:
    app_id: str
    frontend_url: str
    api_url: str
    deployed_sha: str
    token_env: str
    approver_token_env: str | None
    extra_hosts: tuple[str, ...]


class AllowlistedClient:
    def __init__(self, hosts: frozenset[str]) -> None: ...
    def request(self, method: str, url: str, **kw) -> Response: ...  # raises HostNotAllowed


def p95_nearest_rank(samples: Sequence[float]) -> float: ...  # sorted[ceil(0.95 * n) - 1]
def verdict(
    checks: Sequence[CheckResult], mission: MissionResult
) -> Literal["passed", "failed"]: ...
```

Checks run in this order and each records `passed` or `failed` with `http_status` and `latency_ms` [R13.4]:

| Id               | Request                                                                                                                                                    | Passes when                                                         |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| `frontend_index` | `GET <frontend>/`                                                                                                                                          | 200 and `Content-Type` starts with `text/html`                      |
| `api_health`     | `GET /api/v1/health`                                                                                                                                       | 200 and body `{"status": "ok"}`                                     |
| `api_ready`      | `GET /api/v1/ready`                                                                                                                                        | 200                                                                 |
| `me_no_token`    | `GET /api/v1/me` with no header                                                                                                                            | 401                                                                 |
| `me_test_token`  | same with `Authorization: Bearer test:alice`                                                                                                               | 401 [R13.3]                                                         |
| `me_demo_token`  | same with the demo token                                                                                                                                   | 200 and `apps` contains the app id                                  |
| `mission_run`    | `POST /api/v1/missions` with a fresh `Idempotency-Key`, poll every 2 seconds up to 300 seconds, approve with the approver token when the scenario needs it | terminal `succeeded` and every required Verification_Check `passed` |
| `latency_p95`    | 5 warm-up requests, then 50 sequential `GET /api/v1/me`                                                                                                    | nearest-rank p95 at most 500 ms [SPEC section 8]                    |

The first request is timed separately as `cold_start_ms`. The mission comes from the first mission step of `docs/demo/<app_id>-scenario.json` (field `hosted_mission`). When that mission needs an approval, a second token is required because self-approval is off by default [HS R13, ME R12]; a missing approver variable then gives exit 2. The approver token belongs to an Identity_Key (issuer and subject) that differs from the requester, and the decision is posted within the Effective_Approval_TTL of the app (300 seconds for `home`, 900 seconds for `cloud`), which the scenario file records as `approval_ttl_seconds`.

The client is built with the allowlist `{frontend host, api host} ∪ extra_hosts` and raises `HostNotAllowed` for anything else. `other_app_hosts_contacted` is therefore always 0 and is recorded as such [R13.8]. Every printed or written string passes through the Redactor and a literal masking of the token values [R13.11].

The evidence file `docs/evidence/hosted/<app_id>-<UTC timestamp>.json` carries `app_id`, `frontend_url`, `api_url`, `run_at`, `deployed_sha`, `deployed_sha_source: "operator_asserted"`, `checks`, `mission` (state, tool invocation count, `provider_id` from the agent run, verification results), `requests_sent`, `request_log_sha256` and `result` [R13.9]. The file is written only after the last request returns. `request_log_sha256` is the digest of the ordered method, path and status list; it helps a reader spot a trimmed file, but nobody can verify a hosted run after the fact, and the document says so. Exit 0 only when every check passed, 1 when any failed, 2 for a missing argument or token variable [R13.10].

**Gate rules for hosted evidence** [R13.12 to R13.14, R10.11]: `run_at` within 7 days, `result` `passed`, both URLs begin with `https://`, the `api_url` of `cloud` differs from that of `home`, and for DOD-05 each of `cloud` and `home` has a mission whose `provider_id` is not `fake`, outcome `completed` and at least one successful tool invocation.

### Aggregate suites and markers [R14 to R19, R22]

Markers are registered in `pyproject.toml` `[tool.pytest.ini_options]` (`z001` to `z015`, `dod02`, `injection`) with `--strict-markers`, so a mistyped marker fails collection [R22.1]. `tests/contract/test_markers_complete.py` collects each marker and fails when the selected count is below the minimum in `acceptance-table.json`.

**Restart and resume harness** [R14]. `tests/support/procs.py` starts the API and the Worker as separate OS processes with `ZOGO_WORKER_LEASE_SECONDS=10` and `ZOGO_WORKER_POLL_INTERVAL_SECONDS=1`. `hard_kill(pid)` calls `os.kill(pid, SIGKILL)` on Linux and `taskkill /PID <pid> /F /T` on Windows [R14.2].

Crash points are made deterministic with test-only database gates, not with production hooks. The harness installs, in the test database only, an `AFTER INSERT` trigger on a mission-engine table that waits on a PostgreSQL advisory lock which the test holds. The trigger runs inside the worker's transaction, so the blocked statement has not committed, and everything committed earlier is visible to the test.

| Case | Crash point                                         | Gate placed on                   | State at kill                                            | Assertions                                                                                                        |
| ---- | --------------------------------------------------- | -------------------------------- | -------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| 1    | Task `running`, tool call in flight                 | insert into `tool_invocation`    | Task `running` committed, no invocation row              | second Worker reclaims, `lease_epoch` increased, Mission reaches a terminal state within the bound [R14.3, R14.4] |
| 2    | After Action_Intent, before Action_Receipt          | insert into `action_receipt`     | intent committed, provider write counted, receipt absent | Mission `needs_attention`, `state_reason` `unresolved_action`, write count unchanged by the second Worker [R14.5] |
| 3    | After Action_Receipt, before the Postcondition_Read | insert of the Postcondition_Read record (`evidence_item` or `verification_check`, per ME R13.9) | receipt committed                                        | zero additional writes, Mission `succeeded` or `verifying` per the Transition_Table [R14.6]                       |
| 4    | API process killed and restarted during `running`   | none (API only)                  | Mission `running`                                        | same `mission_id`, allowed state, contiguous event sequence from 1 [R14.7, ME R8.7]                               |

Table names are looked up from the catalog at run time, so the harness follows the ME data model without hard-coding schema names. `count_provider_writes()` is implemented per mission type: Cloud counts requests at its Git provider stub, Home counts simulator state changes, and Status Desk counts rows in `notice`. Each case runs for the three write-capable missions (Cloud remediation, Home containment with the Simulator, Status Desk publish), giving 12 tests per platform, and records the mission type and platform in JUnit properties [R14.8, R14.11]. All tests use `FakeRuntime` or `FakeModelGateway` under the socket guard [R14.9].

**Idempotency aggregate** [R15]. `test_idempotency_aggregate.py` sends 20 concurrent mission creations with one key, a repeated approval, a re-run of a task whose receipt exists, 20 replays of one Home event, and a same-key different-body request (409 `idempotency_key_conflict`), for all three apps. For each app it asserts `provider write count == number of distinct Action_Hash values` [R15.7]. A property test drives one to ten duplicate submissions of one hash (property 24).

**Injection and hostile documents** [R16]. The suite runs the 40-string corpus of AR R11 against each app through eight channels, with a `fake` model profile that scripts a disallowed tool call, an out-of-scope `app_id` and a success claim. It writes `build/injection-summary.json` with `cases_total`, `cases_passed`, `apps` and `corpus_sha256`. The corpus digest is the SHA-256 of `tests/fixtures/injection_corpus.json` bytes [R16.6]. The 12-file malicious document set is indexed by `tests/fixtures/malicious_documents/index.json` with the documented rejection code per file [R16.5].

**Tenant isolation aggregate** [R17]. `check_tenant_registry.py` queries `information_schema.columns` for every table with a `tenant_id` column in `platform`, `app_cloud`, `app_home` and `app_status_desk`, matches each to a registered negative test, prints `TENANT_REGISTRY tables=<n> covered=<m>` and exits 1 naming each uncovered table. It exits 2 when the table count is zero or a schema is missing [R17.3, R17.4]. The Z-002 run records `tables_total` and `tables_covered` and the gate fails when they differ [R17.8].

**Observability evidence** [R18]. `test_observability_evidence.py` runs one mission per app with the in-memory span exporter and JSON log handler. It reads the `X-Correlation-ID` response header, then counts log records of that mission whose `correlation_id` differs, spans lacking the attribute, and canary occurrences across logs, spans, Mission_Events, Audit_Events, `agent_run` rows, `tool_invocation` rows, API responses and the report. It writes `docs/evidence/observability/<app_id>.json` only after all assertions pass [R18.6]. The gate fails Z-014 when any file has mismatches or canaries, fewer than 10 records or fewer than 10 canaries [R18.7]. No Grafana or collector is needed [R18.8].

**Security report** [R19]. `build_security_report.py` collects the scanner results for `uv.lock`, `pnpm-lock.yaml`, the working tree and bundles, the passed and failed counts of `z002` and `z005`, and the active allowlist entries, and writes `docs/evidence/security/security-report.json`. It exits 1 on any unallowlisted high or critical finding, secret finding, bundle finding or failed authorization test, and exits 2 when a scanner result is missing. An allowlist entry past its expiry, or one whose expiry is more than 90 days after its entry date, counts as absent [R19.3, R19.4]. The five `review_gates` entries carry `status`, `justification`, `reviewed_by` and `reviewed_on`. The device-actuation gate is `not_applicable` only while no Device_Action_Provider other than `simulator` and `contract_fake` is registered. The predictive-feature gate is `satisfied` only with a passed Z-010 run. `docs/security/security-review-<date>.md` must be dated within 30 days of generation [R19.5 to R19.8].

### Evidence register, recorder, merge and gate [R20, R21]

**Acceptance table.** `docs/evidence/acceptance-table.json` holds the table of [R20] in machine form and is the only input of the gate and the recorder for ids, environments and minimums. `tests/contract/test_acceptance_table_matches_spec.py` parses the table in `requirements.md` and asserts equality with the JSON, so the two cannot drift.

```json
{
  "schema_version": 1,
  "items": [
    {
      "id": "Z-003",
      "title": "Two independent applications",
      "kinds": ["automated_test", "hosted_run"],
      "requirements": [
        {
          "environment": "ci_linux",
          "min_tests": 12,
          "selector": "uv run pytest -m z003"
        },
        {
          "environment": "hosted",
          "min_runs": 2,
          "per_app": ["cloud", "home"],
          "selector": "verify_hosted.py"
        }
      ]
    }
  ]
}
```

**Recorder.**

```python
@dataclass(frozen=True)
class ParsedArtifact:
    kind: Literal["junit", "playwright", "check_report", "transcript", "hosted", "conformance"]
    executed: int
    passed: int
    failed: int
    skipped: int
    test_ids: tuple[str, ...]
    skipped_ids: tuple[str, ...]


def parse_artifact(path: Path, kind: str | None) -> ParsedArtifact: ...
def record_run(entry: EvidenceEntry, run: EvidenceRun) -> EvidenceEntry: ...  # pure
def is_evidence_current(
    sha: str, head: str, changed_since: Callable[[str, str], list[str]]
) -> bool: ...
```

- JUnit: the parser counts `<testcase>` elements and ignores the `tests` attribute. A child `<failure>` or `<error>` counts as failed, `<skipped>` as skipped, nested suites are walked. Test ids are `classname::name`. XML is parsed with `defusedxml`.
- Playwright JSON: walks suites, specs and tests. `expected` is passed, `unexpected` and `flaky` are failed, `skipped` is skipped.
- Transcript: each step is one check, passed when `exit_code` is 0.
- Conformance report: executed is the sum of `cases_total`.
- Result: `passed` only when `executed > 0`, `failed == 0` and `skipped == 0`, counting a skip as acceptable only when its message starts with `zogo-live-skip:`. Otherwise the recorder writes `failed`, prints the first 20 failing or skipped names and exits 1 [R20.6].
- The command line has no option for counts or result [R20.8]. It copies the artifact to `docs/evidence/artifacts/<ID>/<run_id>.<ext>`, hashes the copied bytes and appends the run. The `run_id` is `<UTC yyyymmddThhmmssZ>-<environment>-<sha7>`. `test_ids` becomes the sorted union of the existing ids and the new ids, each once [R20.9].
- Writes are atomic: write a temporary file next to the target, validate it against the schema, then rename.
- `--commit <sha>` must satisfy `is_evidence_current`: the commit is `HEAD`, or an ancestor of `HEAD` from which every path listed by `git diff --name-only <commit> HEAD` lies in the Neutral_Path_Set [R20.7]. A Transcript or hosted run produced before a later evidence commit stays recordable. With `sha == head` the function accepts only `HEAD` and nothing else changes.
- A tracked file modified outside `docs/evidence/` makes the recorder exit 2 [R20.7].
- For hosted runs the recorder accepts only a file written by `verify_hosted.py` with `result` `passed`, and copies it as the artifact [R20.10].
- Mode `--task <spec>:<task_id>` records a JUnit artifact for a spec task into `docs/evidence/artifacts/tasks/<spec>/<task_id>.xml` and an entry in `docs/evidence/task-evidence.json` (command, artifact path, digest, tested commit), which [R25.2] needs.
- Companion files. The Z-005 and Z-010 gates read `build/injection-summary.json` and `build/z010-evaluation.json`, which are not committed. The recorder accepts `--companion <role>=<file>` with the roles `injection_summary` and `z010_evaluation`, copies each file next to the artifact and records it in `artifact.companions` with its SHA-256 digest [R20.3, R20.5].

**JUnit merge.** `merge_junit.py a.xml b.xml --out all.xml` concatenates testcases under one `testsuites` root, sums counts and exits 1 when an input is missing or unparsable. It adds no testcase. The DOD-10 run uses the merged file [R9.12, R20 table].

**Gate** [R21]. The gate reads `acceptance-table.json`, the matrix rows `Z-001` to `Z-015`, and one entry per id.

```python
@dataclass(frozen=True)
class ItemVerdict:
    id: str
    status: Literal["satisfied", "missing", "insufficient", "stale", "tampered"]
    runs_checked: int
    messages: tuple[str, ...]


def evaluate_item(
    item: TableItem, entry: EvidenceEntry | None, ctx: GateContext
) -> ItemVerdict: ...
def evaluate_gate(
    table: Table, entries: Mapping[str, EvidenceEntry], ctx: GateContext
) -> GateReport: ...
```

`GateContext` holds injected functions for git ancestry, file reads and `today`. The pure evaluator has no I/O.

Evaluation per item, in order:

1. No entry gives `MISSING <id>` [R21.2].
2. Schema error in any entry stops the run with exit 2, path and first message [R21.3].
3. For each environment requirement find a run with `result` `passed`, `tests_failed` 0 and `tests_skipped` 0 and `tests_executed >= min_tests` (or enough hosted runs per app). Otherwise `INSUFFICIENT <id> <environment> <reason>` [R21.4].
4. Digest and recount: read each artifact, recompute SHA-256, parse again and compare counts. A mismatch gives `EVIDENCE_TAMPERED <id> <run_id>` [R21.5].
5. Staleness: `git diff --name-only <tested_commit_sha> HEAD` filtered by the Neutral_Path_Set. A remaining path gives `STALE <id> <run_id>`. An unknown commit gives `COMMIT_UNKNOWN` [R21.6, R21.7].
6. Item-specific rules: Z-012 and DOD-09 run the guard and the import check and apply [R2.8, R2.10]; hosted rules [R13.12 to R13.14]; observability [R18.7]; security [R19.3, R19.9]; hosting age and restore rehearsal [R12.3, R12.11]; portability [R23.7]; the Z-010 thresholds from CS R19 [R22.6]; the injection summary digest [R16.6].
7. The gate runs the Claims_Check and fails when it fails [R21.10].

Exit precedence is 2 over 1 over 0. The last line is `RELEASE_GATE PASS`, `RELEASE_GATE FAIL <n>` or `RELEASE_GATE ERROR` [R21.12]. `build/release-gate-report.json` has one row per id, `gate_commit_sha` and `exit_code` [R21.11]. The gate reads only files named by the matrix and the table, so an extra file in `docs/evidence/acceptance/` is ignored [R21.14].

**Release status** [R21.15, R21.16]. The `evidence` job writes `docs/evidence/RELEASE-STATUS.md` with the line `Release gate: PASS (<sha>)`. The job commits that file after the gate ran, so `HEAD` moves. The Claims_Check accepts a status `<sha>` that equals `gate_commit_sha` or names an ancestor of `HEAD` from which only Neutral_Path_Set paths changed. The README may say `complete`, `done` or `released` only while that line reads PASS.

### Claims check [R23, R22.8 to R22.10, and the rules of R5, R10, R12, R16, R19, R21]

`docs/claims/banned-phrases.json`:

```json
{"schema_version": 1,
 "includes": ["domains/cloud/banned_claims.json", "domains/home/banned_phrases.json"],
 "banned": [{"id": "BAN_HOSTING", "pattern": "free forever|unlimited|guaranteed uptime|always on|no cost", "scopes": ["readme", "docs"]},
            {"id": "BAN_SECURITY", "pattern": "fully secure|unhackable|zero vulnerabilities|guaranteed secure", "scopes": ["readme", "docs"]},
            {"id": "BAN_INJECTION", "pattern": "immune to prompt injection|prevents prompt injection|injection-proof", "scopes": ["readme", "docs"]},
            {"id": "BAN_HOME", "pattern": "protects your home|prevents fires|prevents leaks|guaranteed safe|real-time protection", "scopes": ["readme", "docs", "bundles"],
             "exempt_sentence_if": ["simulated", "does not"]}],
 "required_statements": [ ... three sentences of R23.3 ... ],
 "required_headings": [ ... eight headings of R23.1 ... ]}
```

`includes` points at the Cloud and Home lists instead of copying them, so the two files cannot drift. `test_claims_includes.py` asserts the merged list contains every pattern of both files.

```python
def scan_text(text: str, path: str, scope: str, rules: Rules, is_spec: bool) -> list[Finding]: ...
def check_readme(
    text: str, matrix: HostingMatrix, compat: Compatibility, release_status: StatusFile | None
) -> list[Finding]: ...
def check_runbook(runbook: str, scenario: Scenario, app_id: str) -> list[Finding]: ...
```

- Matching is case-insensitive, collapses runs of whitespace and ignores Markdown emphasis characters around words. A banned phrase inside a sentence that contains an exempt word (`simulated`, `does not`) is allowed [R22.9].
- In spec files only, a phrase inside an inline code span is a mention, not a claim, so the requirements can name the phrases they forbid. Everywhere else the mention rule does not apply. The Glossary section and fenced blocks are skipped in spec files.
- Required statements are compared after `normalise_text`, whitespace collapse and case folding [R23.3].
- Rule ids: `README_HEADINGS`, `README_STATEMENTS`, `README_DEMO_CREDENTIALS` (no secret-scanner match, no `Bearer` token, an ISO date for account disabling, the `test:<subject>` note), `README_QUOTAS_MATCH_MATRIX`, `README_PORTABILITY_LEVEL`, `README_EVIDENCE_SECTION`, `README_SIMULATION_BOUNDARIES`, `BANNED_PHRASE`, `HOME_RUNBOOK_SIMULATED`, `RUNBOOK_STEPS_MATCH`, `GUIDE_STATEMENTS`, `THREAT_MODEL_STATEMENT`, `HOSTING_PROVIDER_UNVERIFIED`, `RELEASE_STATUS`, `DASHBOARD_CLAIM`, `LOCAL_SETUP_CLAIM`, `LIVE_TOOL_CALL_CLAIM`.
- Output `CLAIM_FAIL <rule> <path>:<line>`. Exit 2 when `banned-phrases.json` is missing or malformed [R23.10].
- Bundles are scanned with `--bundles <dir>` in the `frontend` job. The gate has no built bundles on a clean clone, so it scans source under `apps/*/src` and `packages/ui/src` and also requires the DOD-11 Check_Report from CI, which includes the bundle scan.
- The README claims a verified local setup on a platform only if `docs/evidence/artifacts/Z-001/` holds a Transcript for it [R8.14].

### Demo runbooks and scenario runner [R24]

Each runbook has the sections `Preconditions`, `Preflight`, `Steps`, `Reset`, `If a step fails`. Each `Steps` section has one level-3 heading per `step_id` of the scenario in order [R24.3].

```json
{
  "schema_version": 1,
  "app_id": "home",
  "duration_minutes": 8,
  "approval_ttl_seconds": 300,
  "approver_identity_key": { "issuer": "<oidc issuer>", "subject": "demo-member" },
  "hosted_mission": {
    "mission_type": "home_water_leak_investigation",
    "needs_approval": false
  },
  "steps": [
    {
      "step_id": "start_scenario",
      "action": {
        "method": "POST",
        "path": "/api/v1/home/simulations",
        "body": { "scenario_id": "water_leak_basement_v1" }
      },
      "expected_status": 201,
      "simulated": true,
      "capture": { "simulation_id": "$.simulation_id" }
    }
  ]
}
```

`run_demo_scenario.py --app <id> --target local|hosted` executes each step over HTTP, substitutes captured values, compares status and state or text, prints `STEP <id> PASS` or `STEP <id> FAIL <reason>` and exits 0 only if every step passes. With `--target hosted` it writes a result file under `docs/evidence/hosted/` only when every step passes [R24.7, R24.8]. It measures duration and prints `DURATION_OVER_BUDGET` when the measured local time exceeds the stated minutes by more than 50 percent [R24.10]. `test_demo_reproducible.py` runs it twice on freshly seeded databases and compares result files after removing timestamps and Mission identifiers [R24.9]. Playwright drives the UI path of each scenario with the `fake` model and tags the Home tests `@Z-011`, and checks that each visible success state matches a persisted `succeeded` Mission with passed required checks [R24.13]. The Preflight commands and the failure classes of [R24.11, R24.12] are fixed text in the runbook template and are checked for presence by the Claims_Check.

### Spec and task upkeep [R25]

`scripts/validate_workspace.py` gains these checks, each printing the identifier it fails on:

- The three spec files exist in every spec directory (existing check) [R25.1].
- A task marked `[x]` whose listed verification command has no passed entry in `docs/evidence/task-evidence.json` or `docs/evidence/artifacts/` is reported by task id [R25.2].
- A `TASKS.md` checkbox for Phase 6, Phase 7 or the release gate is marked only when the matching ids are `satisfied` in the last gate report [R25.4].
- `docs/compatibility.md` versions equal the lockfile entries [R25.5].
- `docs/setup-commands.json` and `.env.example` exist [R8.16]; the README does not reference a Dockerfile, a compose file or a Kubernetes manifest [PF R1.7].
- A change to a `check_*` script or `release_gate.py` without a change under `.kiro/specs/reuse-validation/` or `docs/reference/` fails the `backend` job [R25.3]; the job compares `git diff --name-only` against the base branch.

Task lines in `tasks.md` carry the requirement ids and the verification command so that these checks can match them.

## Data Models

All JSON files are written by `write_json` (sorted keys, UTF-8, LF, trailing newline). Every schema sets `additionalProperties: false` and lives in `docs/evidence/schema/`. Dates are RFC 3339 UTC strings or ISO 8601 dates as noted.

### Evidence entry and run [R20.2 to R20.4]

```json
{
  "schema_version": 1,
  "id": "Z-004",
  "title": "Mission durability",
  "required": true,
  "evidence_kinds": ["automated_test", "ci_job"],
  "test_ids": [
    "tests.integration.test_restart_resume::test_kill_running[cloud]"
  ],
  "runs": [
    {
      "run_id": "20260301T101500Z-ci_linux-3fa9c1d",
      "environment": "ci_linux",
      "tested_commit_sha": "3fa9c1d0e5b64c4f8d0b1f0f9a1d2c3b4e5f6a7b",
      "started_at": "2026-03-01T10:12:00Z",
      "finished_at": "2026-03-01T10:15:00Z",
      "tests_executed": 12,
      "tests_passed": 12,
      "tests_failed": 0,
      "tests_skipped": 0,
      "result": "passed",
      "artifact": {
        "path": "docs/evidence/artifacts/Z-004/20260301T101500Z-ci_linux-3fa9c1d.xml",
        "sha256": "<64 hex>",
        "companions": []
      }
    }
  ],
  "simulated_scope": ["model_responses", "provider_stub"],
  "limitations": [
    "Restart tests use FakeRuntime; no real provider was called."
  ],
  "claim_level": null
}
```

| Field                        | Type and rule                                                                                                              |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------------------- | ------- | ----------- | --------------------------------------------------- |
| `id`                         | Acceptance_ID, regex `^(Z-0(0[1-9]                                                                                         | 1[0-5]) | DOD-(0[1-9] | 1[01]))$`, equal to the file name without extension |
| `evidence_kinds`             | non-empty list from `automated_test`, `ci_job`, `hosted_run`, `document_check`                                             |
| `test_ids`                   | sorted, unique; non-empty when `automated_test` is listed                                                                  |
| `runs[].environment`         | `ci_linux`, `ci_windows`, `local`, `hosted`                                                                                |
| `runs[].tested_commit_sha`   | 40 lowercase hex characters                                                                                                |
| `runs[].tests_*`             | integers at least 0; `tests_executed = tests_passed + tests_failed + tests_skipped`                                        |
| `runs[].artifact.companions` | list of `{role, path, sha256}` with role `injection_summary` or `z010_evaluation`. Empty for other ids [R20.3] |
| `simulated_scope`            | values from `model_responses`, `home_sensor_events`, `home_device_action`, `provider_stub`, `oidc_stub`, `local_test_auth` |
| `claim_level`                | `contract_level`, `live_level` for Z-013, otherwise null                                                                   |

The Z-003, DOD-04 and DOD-05 entries add `storage_isolation_level` where [R11.9] requires it; this is the one id-specific field and the schema models it as an optional string enumerated `provider_prefix_scoped` or `adapter_prefix_only`.

### Acceptance table [R20, R21.1]

See the example under the gate component. Each item has `id`, `title`, `kinds`, `requirements` (list of environment requirements with `min_tests` or `min_runs` and `per_app`) and the `selector` command string shown in the written table.

### Conformance report [R7.5]

```json
{
  "schema_version": 1,
  "generated_at": "2026-03-01T09:40:00Z",
  "commit_sha": "<40 hex>",
  "rows": [
    {
      "adapter_kind": "storage",
      "implementation_id": "s3_stub",
      "mode": "stub",
      "cases_total": 11,
      "cases_passed": 11,
      "cases_failed": 0,
      "cases_skipped": 0,
      "skip_reasons": []
    }
  ]
}
```

Row rule: `cases_total = cases_passed + cases_failed + cases_skipped`. `skip_reasons` is non-empty exactly when `cases_skipped` is above zero.

### Transcript [R8.9]

```json
{
  "schema_version": 1,
  "platform": "win32",
  "commit_sha": "<40 hex>",
  "docker_on_path": false,
  "tool_versions": {
    "python": "...",
    "node": "...",
    "pnpm": "...",
    "uv": "...",
    "psql": "..."
  },
  "steps": [
    {
      "step_id": "install_py",
      "command": "uv sync --frozen",
      "started_at": "...",
      "finished_at": "...",
      "exit_code": 0,
      "output_tail": ["..."]
    }
  ]
}
```

`output_tail` holds at most 200 lines, all redacted. `platform` is `win32` or `linux`.

### Hosted run [R13.9]

Fields: `app_id`, `frontend_url`, `api_url`, `run_at`, `deployed_sha`, `deployed_sha_source` (always `operator_asserted`), `checks` (list of `{id, result, http_status, latency_ms}`), `cold_start_ms`, `warmup_requests`, `p95_ms`, `other_app_hosts_contacted` (0), `requests_sent`, `request_log_sha256`, `mission` (`mission_id`, `state`, `tool_invocations_succeeded`, `agent_run` with `provider_id` and `outcome`, `verification_checks`, `requester_identity_key` and `approver_identity_key` as issuer and subject pairs, `approval_ttl_seconds`), `result`.

### reuse-proof.json and reuse-guard.json [R2.7, R2.15]

```json
{
  "schema_version": 1,
  "app_id": "status_desk",
  "baselines": [
    {
      "sha": "<40 hex>",
      "date": "2026-02-10",
      "reason": "Platform complete before Status Desk scaffold",
      "category": "initial"
    }
  ],
  "guard_runs": [
    {
      "run_at": "...",
      "head_sha": "<40 hex>",
      "exit_code": 0,
      "changed_file_count": 143
    }
  ],
  "changed_file_count": 143
}
```

`build/reuse-guard.json` has `exit_code`, `baseline_sha`, `head_sha`, `violations` (list of `{rule, status, path}`), `accepted_core` (list of `{range, path}`) and `changed_files` (list of `{status, path, class}`). It is not committed. The recorder attaches it as the Z-012 artifact and appends a `guard_runs` entry.

### Hosting facts [R12.1]

Two Markdown tables inside `docs/hosting-matrix.md`, with the columns listed under the hosting component. Dates are ISO 8601. `cost_risk` is `none`, `capped` or `uncapped`. A sample provider-facts row:

```text
| provider | fact_key             | value | verified_on | verified_by | source_url                           |
| supabase | pause_threshold_days | 7     | 2026-03-01  | (a person)  | https://supabase.com/docs/...        |
```

The values in the matrix are written only after someone reads the provider's current terms. This design records no provider figure as fact.

### Security report, observability file, task evidence

| File                                           | Fields                                                                                                                                                                                                                                                                                   |
| ---------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `docs/evidence/security/security-report.json`  | `commit_sha`, `generated_at`, `dependency_findings` {critical, high, medium, low}, `unallowlisted_high_or_critical`, `secret_findings`, `bundle_secret_findings`, `allowlist_entries`, `authorization_tests_passed`, `authorization_tests_failed`, `review_gates` (five objects) [R19.2] |
| `docs/evidence/observability/<app_id>.json`    | `app_id`, `mission_id`, `correlation_id`, `log_records_checked`, `log_records_mismatched`, `spans_checked`, `canaries_set`, `canaries_found` [R18.6]                                                                                                                                     |
| `docs/evidence/task-evidence.json`             | `{spec: {task_id: {command, artifact_path, sha256, tested_commit_sha, result}}}` [R25.2]                                                                                                                                                                                                 |
| `docs/evidence/hosting/restore-rehearsal.json` | `run_at`, `source_row_counts`, `target_row_counts`, `result`, `duration_seconds` [R12.11]                                                                                                                                                                                                |
| `build/release-gate-report.json`               | `gate_commit_sha`, `exit_code`, `items` (one `ItemVerdict` per id) [R21.11]                                                                                                                                                                                                              |
| `build/injection-summary.json`                 | `cases_total`, `cases_passed`, `apps`, `corpus_sha256` [R16.6]                                                                                                                                                                                                                           |

### Marker registry [R22.1, R20 table]

| Marker                                         | Source requirements                                                             |
| ---------------------------------------------- | ------------------------------------------------------------------------------- |
| `z001`                                         | fresh-clone transcript steps (not a pytest marker; counted from the Transcript) |
| `z002`                                         | PF 3 to 7 and 9, ME 20.11, CS 21, HS 18, AR 6, Status Desk isolation            |
| `z003`                                         | credential isolation, degraded dependencies                                     |
| `z004`                                         | restart and resume                                                              |
| `z005`, `injection`                            | AR 9, AR 11, CS 15, HS 16, ME 17, Status Desk injection                         |
| `z006`, `z007`, `z008`, `z009`, `z010`, `z011` | upstream suites per the Requirement 20 table                                    |
| `z012`                                         | Status Desk tests                                                               |
| `z014`, `z015`, `dod02`                        | observability, security hygiene, migration round trip and seed idempotence      |

### Repository attributes

`.gitattributes` contains `docs/evidence/** -text` and `*.sh text eol=lf`, `*.md text eol=lf`, `*.json text eol=lf` outside `docs/evidence/`. Evidence files are stored byte-exact, so a digest computed on Linux equals the digest of a Windows checkout. JSON evidence entries are written by `write_json` with LF, so they are identical on both.

## Sequence Diagrams

### Release gate evaluation

```mermaid
sequenceDiagram
    participant Op as Operator or evidence job
    participant G as release_gate.py
    participant T as acceptance-table.json
    participant R as acceptance/*.json
    participant A as artifacts/**
    participant Git as git
    participant C as check_claims
    Op->>G: --evidence-dir --matrix --report
    G->>T: load 26 items, validate against matrix ids
    loop each Acceptance_ID
        G->>R: read entry
        alt entry missing
            G-->>G: MISSING
        else schema invalid
            G-->>Op: exit 2, path and first message
        else
            G->>A: read artifact, sha256, parse, recount
            G->>Git: cat-file tested commit, diff name-only to HEAD
            G-->>G: INSUFFICIENT, TAMPERED, STALE or satisfied
            G->>G: item rules (hosted, observability, security, hosting, portability, Z-010)
        end
    end
    G->>G: guard and import check when Z-012 or DOD-09 exist
    G->>C: run Claims_Check on README, docs, specs, sources
    G-->>Op: write report, print RELEASE_GATE PASS or FAIL n
```

### Core-edit guard

```mermaid
sequenceDiagram
    participant CI as reuse-guard job
    participant S as check_reuse_boundary.py
    participant P as reuse-proof.json and path sets
    participant Git as git
    CI->>S: --app status_desk (fetch-depth 0)
    S->>P: load and validate
    alt missing, malformed, unknown sha, script absent at baseline
        S-->>CI: exit 2 and reason
    else
        S->>Git: diff --name-status --no-renames baseline..HEAD, status --porcelain
        loop each changed path
            S->>S: classify allowed, core, neutral or unclassified
        end
        S->>Git: per segment name-only for core paths
        S->>S: apply record category table, lockfile rule
        S-->>CI: CORE_EDIT, UNCLASSIFIED, CORE_ACCEPTED lines, counts, build/reuse-guard.json
        S-->>CI: exit 0 only with no violation
    end
```

### Hosted verification

```mermaid
sequenceDiagram
    participant Op as Operator
    participant V as verify_hosted.py
    participant FE as Frontend host
    participant API as API host
    Op->>V: --app --frontend-url --api-url --deployed-sha --token-env
    V->>V: build allowlisted client from the two hosts
    V->>FE: GET /
    V->>API: GET health, ready
    V->>API: GET me (no token, test:alice, demo token)
    V->>API: POST missions (Idempotency-Key)
    loop every 2 s up to 300 s
        V->>API: GET missions/{id}
    end
    opt scenario needs approval
        V->>API: POST approvals decision with approver token
    end
    V->>API: GET report
    V->>API: 5 warm-up then 50 GET me, nearest-rank p95
    V->>V: verdict, mask tokens
    V-->>Op: write docs/evidence/hosted/app-timestamp.json only after the last request, exit 0, 1 or 2
```

### Restart and resume evidence capture

```mermaid
sequenceDiagram
    participant PT as pytest -m z004
    participant DB as Test database
    participant W1 as Worker 1
    participant W2 as Worker 2
    participant Rec as record_evidence.py
    PT->>DB: install advisory-lock gate trigger on the chosen table
    PT->>DB: hold the advisory lock
    PT->>W1: start (lease 10 s, poll 1 s), create mission
    W1->>DB: commit task, intent, call provider, reach the gate
    PT->>DB: poll until the pre-gate state is visible
    PT->>W1: hard kill (SIGKILL or taskkill /F)
    PT->>DB: release lock, remove gate
    PT->>W2: start
    W2->>DB: reclaim expired lease, resume or reconcile
    PT->>DB: assert state, lease_epoch, event sequence, write count
    PT-->>Rec: JUnit XML with platform and mission_type properties
    Rec->>Rec: parse, require 12 tests per platform, hash, append run
```

### App registration at start-up

```mermaid
sequenceDiagram
    participant P as API or worker process
    participant L as load_apps (platform_core.registry.loader)
    participant E as installed entry points (group zogo.apps)
    participant A as zogo_status_desk.app
    participant R as App_Registry
    P->>L: load_apps()
    L->>E: entry_points(group="zogo.apps")
    loop each entry point
        L->>A: ep.load() then get_app()
        A-->>L: App_Definition (App_Manifest and module mapping)
        L->>R: validate and register the manifest (duplicate_app_id, unknown_module)
    end
    L-->>P: every discovered App_Definition loaded
    P->>P: build one engine per served app from ZOGO_DATABASE_URL_APP_ID_UPPER and check the role name
    alt any failure
        P-->>P: log distribution, entry point and each error, exit non-zero before binding a port
    end
```

## Correctness Properties

_A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees._

### Prework reflection

The prework produced about 60 testable criteria. Redundant ones were folded before the properties below were written.

- Classification (2.1, 2.2, 2.4, 2.5) and the guard verdict (2.11, 2.12) share one function. Property 1 covers totality and exclusivity. Property 2 covers the verdict as a function of the change set, which subsumes the mutation cases.
- Counting rules in 9.3, 20.5 and 20.6 are one parser. Property 16 covers it. Merging (9.12) is a separate operation and is Property 17.
- Round trip of evidence entries (20.2 to 20.4), reuse-proof (2.7), Transcript (8.9), conformance report (7.5) and security report (19.2) all share the "valid object survives serialisation and parse, unknown field is rejected" shape. Property 28 covers all of them with one generator per schema.
- Claim detection appears in 12.9, 16.9, 19.10, 22.9, 22.10 and 23.3. Property 34 covers banned phrases and the exempt sentence, and Property 35 covers required statements and headings.
- The gate (21.1 to 21.12, 10.11) gives three independent properties: soundness and completeness (30), monotonicity (31) and tamper detection (32). Staleness (21.6, 21.7, 20.7) is Property 33.
- Several hosting, hosted, security and observability rules are single-function threshold checks. Each keeps its own property because the inputs differ (20, 22, 23, 26, 27).
- Criteria about CI wiring, process runs on two operating systems, document content, UI and database role grants are not properties. They are integration, example or smoke tests (see Testing Strategy).
- Property 15 (repeated-run idempotence) combines 1.13, 4.5 and 13.1 because all three assert that repeating a command leaves state unchanged.

### Property 1: Path classification is total and exclusive

_For any_ normalised repository path and any path-set configuration, `classify` SHALL return exactly one of `allowed`, `neutral`, `core` or `unclassified`, the result SHALL follow the precedence allowed, neutral, core, and a path inside a core prefix and outside every allowed and neutral entry SHALL be `core`.

**Validates: Requirements 2.1, 2.2, 2.4, 2.5**

### Property 2: The guard verdict is monotonic in the change set

_For any_ change set that the guard accepts, adding one path classified as `core` (outside accepted record ranges) SHALL make the guard exit 1 and print `CORE_EDIT` for that path, adding one `unclassified` path SHALL make it exit 1 and print `UNCLASSIFIED`, and adding only `allowed` or `neutral` paths SHALL leave exit 0. Removing a violating path SHALL never turn an accepted set into a rejected one.

**Validates: Requirements 2.1, 2.4, 2.5, 2.11, 2.12**

### Property 3: Lockfile changes are accepted only when additive and scoped to the app

_For any_ pair of lockfile texts, `lockfile_change_ok` SHALL accept the change if and only if the diff has zero removed lines and every added entry is an importer or package entry of the app or reachable only from it, and SHALL reject any change that alters or removes an existing entry.

**Validates: Requirements 2.3**

### Property 4: Core_Change_Record ranges decide accepted core edits

_For any_ list of Core_Change_Records and any assignment of changed core files to commit segments, a core file SHALL be accepted if and only if its segment is bounded by a record of category `unrelated_to_third_app`, every core change after the last record SHALL be a violation, and any record of category `required_by_third_app` SHALL make the gate fail Z-012 and DOD-09.

**Validates: Requirements 2.8, 2.9, 2.10**

### Property 5: App registration is independent of discovery order and isolated per app

_For any_ set of installed entry points in the `zogo.apps` group and any permutation of the set, `load_apps` (the platform-foundation App_Loader) SHALL produce the same registry contents, SHALL reject a duplicate `app_id` with `duplicate_app_id`, SHALL reject an App_Definition whose manifest names a module absent from its own Module_Allowlist with `unknown_module`, and SHALL load no entry point of a group outside the allowlist. Adding or removing one app SHALL NOT change the registrations of another.

**Validates: Requirements 2.13, 1.9**

### Property 6: Python import violations are reported if and only if a forbidden import statement exists

_For any_ generated Python source and any rule set, the scanner SHALL report a violation if and only if an `Import` or `ImportFrom` node (absolute or relative, at any nesting) names a forbidden module for that file's location, SHALL ignore the same names inside comments, docstrings and string literals, and SHALL report exit 2 for a source that does not parse. No file is exempt: `services/api/app_modules.py` is scanned like every other file.

**Validates: Requirements 1.9, 1.10, 3.1, 3.2, 3.5, 3.8**

### Property 7: TypeScript import violations follow resolved specifiers

_For any_ generated TypeScript source, importing file location and set of app names, the scanner SHALL report a violation if and only if some import, export-from, dynamic import or `require` specifier resolves under `apps/` or `domains/` from `packages/`, or resolves into another app directory or names another app's package from `apps/<app>/`, and SHALL ignore specifiers inside comments and strings that are not import positions.

**Validates: Requirements 3.3, 3.4**

### Property 8: Doc sample extraction and validation

_For any_ Markdown document, `extract_samples` SHALL return exactly the fenced blocks whose info string is `zogo-sample:<kind>` with the correct opening line number, SHALL raise an error for any unknown `<kind>`, and a `shell` sample SHALL pass if and only if every command begins with `uv`, `pnpm`, `python` or `git`.

**Validates: Requirements 5.3, 5.4, 5.5**

### Property 9: Interface drift needs a contract version bump

_For any_ interface snapshot and any change to a method signature, the snapshot check SHALL fail if the matching `CONTRACT_VERSIONS` value is unchanged and SHALL pass when the value has been increased, and an unchanged signature SHALL always pass.

**Validates: Requirements 5.9**

### Property 10: Generated files are deterministic

_For any_ file set, any order in which the file system lists it and any modification times, building the template archive twice SHALL produce byte-identical archives and equal SHA-256 digests, and generating the manifest reference twice from one schema SHALL produce identical text.

**Validates: Requirements 5.7, 6.6, 6.7**

### Property 11: Scaffolding substitutes every placeholder and rejects invalid ids

_For any_ app id and title, `new_app` SHALL succeed if and only if the id matches `^[a-z][a-z0-9_]{2,31}$` and the target is absent or empty, a successful output SHALL contain no `{{` and SHALL contain the id, title and package name in every placeholder position, and a rejected call SHALL write no file.

**Validates: Requirements 6.2, 6.3**

### Property 12: Conformance reports are internally consistent

_For any_ set of case results across adapter kinds and implementations, the report SHALL satisfy `cases_total = cases_passed + cases_failed + cases_skipped` for every row, SHALL list `skip_reasons` exactly when cases were skipped, SHALL validate against its schema, and `run_contract_suites` SHALL exit 0 if and only if no case failed and every kind has at least two implementations and eight distinct cases.

**Validates: Requirements 7.4, 7.5, 7.8**

### Property 13: Real and fake adapters are equivalent under the shared cases

_For any_ adapter kind and any generated request sequence within the case grammar, every registered implementation of that kind (stub-backed real adapters and fakes) SHALL return equal result fields or raise equal documented error codes.

**Validates: Requirements 7.2, 7.6**

### Property 14: The fresh-clone environment is minimal and Docker-free

_For any_ environment mapping and any PATH listing, `filter_environment` SHALL return a mapping whose keys are a subset of the nine allowed names, SHALL set `HOME` and `USERPROFILE` to the new directory, and SHALL contain no PATH entry whose directory lists `docker`, `docker-compose`, `podman` or `kubectl` (with the Windows executable extensions).

**Validates: Requirements 8.4, 8.11**

### Property 15: Repeated runs of setup and provisioning commands are idempotent

_For any_ valid arguments (member lists, tenant name, number of repetitions k at least 1), running the Status Desk seed, the Status Desk migration upgrade or `provision_demo` k times SHALL leave every table row count and the stored content equal to the state after the first run.

**Validates: Requirements 1.13, 4.5, 13.1**

### Property 16: Artifact counting and the pass rule

_For any_ generated JUnit document (including nested suites, failures, errors and skips) the parser SHALL report `executed = passed + failed + skipped`, SHALL count errors as failed, SHALL ignore the declared `tests` attribute, SHALL be unchanged by suite nesting and testcase order, and `result` SHALL be `passed` if and only if `executed > 0`, `failed = 0` and every skip carries the live-provider prefix.

**Validates: Requirements 9.3, 20.5, 20.6**

### Property 17: JUnit merge adds counts and fails on a bad input

_For any_ list of JUnit documents, the merged document SHALL have counts equal to the sums, SHALL contain every testcase exactly once, and the merge SHALL exit 1 if any input is missing or unparsable.

**Validates: Requirements 9.12**

### Property 18: Workflow pin and permission check

_For any_ workflow text, the checker SHALL flag exactly the `uses:` entries that are not local actions and do not end in `@` followed by 40 hexadecimal characters, and SHALL flag a `write` permission on any job that a fork pull request triggers.

**Validates: Requirements 9.7, 9.9**

### Property 19: Environment templates stay separated

_For any_ set of app environment templates, `check_env_separation` SHALL report a finding if and only if some template holds a database, storage, secret or approval TTL variable that belongs to another app, two templates hold the same secret name with the same placeholder, or a frontend template holds a variable without the `VITE_` prefix or with a secret-like name.

**Validates: Requirements 10.4, 10.5**

### Property 20: Hosting matrix rules

_For any_ hosting matrix and any date `today`, `check_matrix` SHALL return findings if and only if a selected row has a missing or non-HTTPS source, a `verified_on` older than the maximum age (inclusive boundary) or in the future, a runtime below the minimum, an uncapped cost risk without a named acknowledgement, a missing required provider fact, or a keepalive interval above half of the pause threshold. Unselected rows SHALL never produce findings, and parsing then rendering the table SHALL give the same rows.

**Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7**

### Property 21: The hosted client never leaves its allowlist and never prints a token

_For any_ URL and any token strings, `AllowlistedClient` SHALL raise `HostNotAllowed` for every host outside the allowlist before sending, the recorded `other_app_hosts_contacted` SHALL be 0, and no output or evidence text SHALL contain any supplied token value.

**Validates: Requirements 13.8, 13.11, 8.10**

### Property 22: Hosted verdict and latency percentile

_For any_ list of check results and mission result, `verdict` SHALL be `passed` if and only if every check passed and the mission is `succeeded` with every required Verification_Check passed, and _for any_ 50 latency samples `p95_nearest_rank` SHALL equal the 48th smallest value and the latency check SHALL pass if and only if that value is at most 500 ms.

**Validates: Requirements 13.6, 13.7, 13.9, 13.10**

### Property 23: Hosted evidence is accepted only when current, distinct and live

_For any_ set of hosted runs and any gate date, the gate SHALL accept hosted evidence if and only if every run has `result` `passed`, `run_at` within 7 days, HTTPS URLs, the `api_url` of `cloud` different from that of `home`, and, for DOD-05, an agent run whose `provider_id` is not `fake`, outcome `completed` and at least one successful tool invocation.

**Validates: Requirements 13.12, 13.13, 13.14, 10.11**

### Property 24: Duplicate submissions produce one provider write per action hash

_For any_ sequence of 1 to 10 duplicate submissions of one Action_Hash, in any order and any concurrency interleaving the fake provider supports, the provider write-call count SHALL equal 1, and for any set of distinct hashes it SHALL equal the number of distinct hashes.

**Validates: Requirements 15.9, 15.7**

### Property 25: Tenant registry coverage

_For any_ set of tenant-owned tables and any set of registered negative tests, `covered` SHALL equal the size of their intersection, the check SHALL exit 1 and name every uncovered table when `covered` is below `tables`, and SHALL exit 2 when the table set is empty or a schema is missing.

**Validates: Requirements 17.3, 17.4, 17.8**

### Property 26: Observability evidence counts and thresholds

_For any_ set of log records, spans and canary values, the mismatch count SHALL equal the number of records whose `correlation_id` differs from the recorded one, the canary count SHALL equal the number of occurrences of any canary in the scanned sinks, and the gate SHALL accept an observability file if and only if mismatches and canaries found are 0, records checked is at least 10 and canaries set is at least 10.

**Validates: Requirements 18.3, 18.5, 18.7**

### Property 27: Security report verdict and allowlist expiry

_For any_ scanner counts, allowlist entries and date, an entry SHALL be active if and only if it has not expired and its expiry is at most 90 days after its entry date, and the script SHALL exit 1 if and only if some high or critical finding has no active entry, or secret findings, bundle findings or failed authorization tests are above 0, and SHALL exit 2 when a scanner result is missing.

**Validates: Requirements 19.3, 19.4, 19.9**

### Property 28: Schemas round-trip valid objects and reject unknown fields

_For any_ valid Evidence_Entry, reuse-proof file, Transcript, Conformance_Report or security report, serialising with `write_json` and parsing SHALL give an equal object, and adding any unknown field at any depth SHALL be rejected by schema validation (exit 2 in the gate).

**Validates: Requirements 20.2, 20.3, 20.4, 21.3, 2.7, 8.9, 7.5, 19.2**

### Property 29: Recorded test ids are the sorted union

_For any_ two artifacts recorded in either order for one Acceptance_ID, `test_ids` SHALL equal the sorted set union of the ids of both, with each id exactly once, and recording an artifact again SHALL leave `test_ids` unchanged.

**Validates: Requirements 20.9**

### Property 30: The gate is sound and complete

_For any_ evidence register over the 26 Acceptance_IDs, the gate SHALL exit 0 if and only if every id has an entry that validates and, for every environment requirement of the acceptance table, holds a passed run with 0 failed, 0 skipped and at least the minimum tests (or required hosted runs per app), with matching digest, current commit and the item-specific rules satisfied. Every other register SHALL exit 1 (or 2 for a schema error) and the final line SHALL match the exit code.

**Validates: Requirements 20.1, 21.1, 21.2, 21.4, 21.11, 21.12, 10.11**

### Property 31: The gate is monotone in evidence quality

_For any_ register accepted by the gate, deleting an entry or a run, lowering `tests_executed`, raising `tests_failed` or `tests_skipped`, removing a required environment run, or setting a result to `failed` SHALL make the gate exit non-zero.

**Validates: Requirements 21.4, 21.13**

### Property 32: Digest and recount tampering is always detected

_For any_ recorded run and any single-byte change to its artifact or companion file, the gate SHALL report `EVIDENCE_TAMPERED` for that run, and a change to a recorded count that disagrees with the re-parsed artifact SHALL be reported the same way. The same SHALL hold for a changed injection corpus digest.

**Validates: Requirements 21.5, 16.6**

### Property 33: Staleness follows changes outside the neutral paths

_For any_ tested commit and any set of paths changed after it, the run SHALL be stale if and only if at least one changed path is outside the Neutral_Path_Set, an unknown commit SHALL give `COMMIT_UNKNOWN`, and `is_evidence_current` SHALL accept a commit if and only if it is HEAD or an ancestor from which only neutral paths changed.

**Validates: Requirements 21.6, 21.7, 20.7**

### Property 34: Banned claims are detected wherever they hide

_For any_ text containing a banned phrase in any letter case, with any whitespace between words and any Markdown emphasis around it, the scanner SHALL report the file and line unless the phrase is inside a sentence containing an exempt word, and _for any_ text containing no banned phrase the scanner SHALL report nothing. In spec files a phrase inside an inline code span SHALL be treated as a mention.

**Validates: Requirements 12.9, 16.9, 19.10, 22.9, 22.10**

### Property 35: Required statements and headings are checked after normalisation

_For any_ README text, the check SHALL pass the required statements if and only if each of the three sentences appears after whitespace normalisation and case folding, and SHALL name each missing level-2 heading; deleting any required sentence or heading from a passing README SHALL cause exit 1.

**Validates: Requirements 23.1, 23.3, 23.10, 23.11**

### Property 36: Completion words need a passing release status

_For any_ README text and release status file, the words `complete`, `done` or `released` next to the project status SHALL be accepted if and only if the status line reads `Release gate: PASS (<sha>)` and the sha equals the gate commit or is an ancestor of HEAD with only neutral paths changed.

**Validates: Requirements 21.15, 21.16**

### Property 37: Marker minimums

_For any_ collected test list with markers and any minimum table, the marker check SHALL fail if and only if some marker selects fewer tests than its minimum, and SHALL name each such marker.

**Validates: Requirements 22.1, 1.14**

### Property 38: Runbook headings match the scenario, and the duration budget is exact

_For any_ ordered list of step ids, the runbook check SHALL pass if and only if the `Steps` section has one level-3 heading per id in the same order, and `DURATION_OVER_BUDGET` SHALL be printed if and only if the measured duration is more than 1.5 times the stated minutes.

**Validates: Requirements 24.3, 24.10**

### Property 39: Done tasks need evidence

_For any_ `tasks.md` text and evidence index, `validate_workspace` SHALL report a task if and only if it is marked `[x]` and its verification command has no passed entry with a matching digest and a nonzero test count, and SHALL report a `TASKS.md` checkbox if and only if it is marked while a mapped Acceptance_ID is not `satisfied` in the last gate report.

**Validates: Requirements 25.2, 25.4**

## Error Handling

### Exit codes and finding codes

Every script follows one convention: 0 all checks passed, 1 at least one check failed, 2 invalid arguments, missing input or malformed input. A script that finds both prints both and exits 2. Output lines have the form `<CODE> <location> <detail>` so tests assert codes, not prose.

| Script                             | Exit 1 finding codes                                                                       | Exit 2 conditions                                                                                                 |
| ---------------------------------- | ------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------- |
| `check_reuse_boundary.py`          | `CORE_EDIT`, `UNCLASSIFIED`                                                                | missing or malformed proof file, unknown baseline commit, required script absent at baseline, unparsable lockfile |
| `check_import_boundaries.py`       | `IMPORT_VIOLATION`                                                                         | a scanned file does not parse                                                                                     |
| `check_doc_samples.py`             | `DOC_SAMPLE_FAIL`, `DOC_SAMPLE_DRIFT`                                                      | unknown `zogo-sample` kind, missing guide                                                                         |
| `new_app.py`                       | none                                                                                       | invalid id, target not empty, placeholder left after render                                                       |
| `run_contract_suites.py`           | failed case, kind below two implementations or eight cases                                 | pytest collection error, report fails its schema                                                                  |
| `fresh_clone_check.py`             | a failed or timed-out step                                                                 | non-empty work directory, target database not empty, missing `ZOGO_FRESH_CLONE_*`                                 |
| `check_env_separation.py`          | `ENV_CROSS_APP`, `ENV_DUPLICATE_SECRET`, `ENV_FRONTEND_NAME`                               | template file unreadable                                                                                          |
| `check_hosting_matrix.py`          | `HOSTING_*` codes of the hosting table                                                     | matrix cannot be parsed                                                                                           |
| `verify_hosted.py`                 | any failed check, mission not `succeeded`                                                  | missing argument or token variable, approver token missing when the scenario needs approval                       |
| `record_evidence.py`               | result `failed` (zero tests, failure, unaccepted skip)                                     | stale commit, dirty tracked files outside `docs/evidence/`, artifact kind mismatch, unparsable artifact           |
| `merge_junit.py`, `check_junit.py` | missing or unparsable input; zero tests; unaccepted skip                                   | bad arguments                                                                                                     |
| `release_gate.py`                  | `MISSING`, `INSUFFICIENT`, `EVIDENCE_TAMPERED`, `STALE`, `COMMIT_UNKNOWN`, item-rule codes | entry fails its schema, matrix and table ids disagree                                                             |
| `check_claims.py`                  | `CLAIM_FAIL <rule> <path>:<line>`                                                          | `banned-phrases.json` missing or malformed                                                                        |
| `build_security_report.py`         | open findings, secrets, failed authorization tests, missing review file                    | scanner result missing or unreadable                                                                              |
| `check_tenant_registry.py`         | `TENANT_REGISTRY` with uncovered tables                                                    | zero tables or a schema missing                                                                                   |
| `provision_demo`                   | `not_a_demo_tenant`                                                                        | environment `local` or `test`, confirmation mismatch, malformed `--member`                                        |

### Behaviour rules

- **Fail closed.** A check that cannot read its input exits 2. It never reports success for an input it did not read. Examples: an empty table set (property 25), zero testcases (property 16), a lockfile that does not parse (property 3).
- **No success without parse.** The recorder writes `result` only from the parsed artifact. A parse error aborts with exit 2 and writes nothing.
- **Atomic writes.** Evidence entries, reports and the proof file are written to a temporary file in the same directory, validated, then renamed. A crash leaves the old file intact.
- **No secrets in output.** Scripts that touch tokens or database URLs pass every line through the Redactor and mask the literal token values. Exceptions are caught at the entry point and reported as a code and a short message without the exception text of HTTP or database libraries.
- **No silent skips.** The only accepted skip reason starts with `zogo-live-skip:`. `ZOGO_TEST_DATABASE_URL` unset fails integration collection with a message naming it [PF R14.10, R11.8].
- **Gate offline.** The gate imports no network or database library, and a test asserts that by running it under the socket guard and with `ZOGO_TEST_DATABASE_URL` unset [R21.17].
- **Stale hosting data blocks release, not development.** `check_hosting_matrix.py` fails only when run with `--max-age-days`. A developer running the suite locally is not blocked by an old row, and the preflight of each runbook and the gate both call it with 30.
- **Honest degraded states.** The demo runbooks tell the presenter what to say for a paused database, a model outage, an expired approval and a `needs_attention` mission. They never tell the presenter to hide a failure or edit a stored result [R24.12].

## Testing Strategy

### Approach

Two layers. Property-based tests cover the 39 properties against the pure functions of `scripts/zogo_release/`. Example, contract, integration and end-to-end tests cover the scripts as programs, the database and process behaviour, and the documents. No test needs Docker, Kubernetes or a network outside `127.0.0.1` and `::1`, except the optional live provider subset and the operator-run hosted verification [R7.11, R9.2]. A task is complete only with executed test evidence, recorded through `record_evidence.py --task` [R25.2].

### Tools

| Area                  | Tool                                                                               |
| --------------------- | ---------------------------------------------------------------------------------- |
| Python property tests | Hypothesis, at least 100 examples per property, with the seed printed in CI output |
| Python example tests  | pytest, `defusedxml`, `jsonschema`, a temporary git repository fixture             |
| Frontend              | Vitest with React Testing Library, Playwright with `@axe-core/playwright`          |
| Process tests         | `subprocess` in tests only, `hard_kill`, a PostgreSQL advisory-lock gate           |
| Stubs                 | local HTTP stub servers on `127.0.0.1` for providers, JWKS, S3 and Git             |

No property-based testing is written from scratch.

### Property-based test rules

- One property-based test per property, in `tests/unit/release_tools/test_prop_<nn>_<slug>.py`.
- Each test carries the tag `Feature: reuse-validation, Property {number}: {title}` as a comment and in the Hypothesis `note`.
- At least 100 examples per test (`@settings(max_examples=100)`). Database-backed properties (15, 24) use small bounded data and roll back each example.
- Generators build real objects: path lists with prefix-aware strategies, Python sources assembled from node templates (so a generated import is known to exist), JUnit trees, lockfile pairs, matrices with date offsets around the boundary, registers with random mutations.
- Git-dependent properties (4, 33) use an in-memory history double that implements the `GateContext` functions. A few example tests run the real git functions in a temporary repository.
- Properties 13 and 24 run against stub and fake adapters only, never a live service.

### Layer map

| Properties                              | Layer                                                    |
| --------------------------------------- | -------------------------------------------------------- |
| 1 to 4, 6 to 12, 14, 16 to 23, 25 to 39 | pure unit, no I/O (history and file system are injected) |
| 5                                       | unit with fake entry points and registries               |
| 13                                      | contract suite with local stub servers                   |
| 15, 24                                  | integration with PostgreSQL and a counting fake provider |

### Tests of the scripts themselves [R2.11, R2.12, R3.9, R7.9, R21.13, R23.11]

Each script has a test that proves it can fail and a test that proves it passes on a clean input. The mutation tests run against a temporary clone so the real repository is never touched.

| Script                       | Test                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `check_reuse_boundary.py`    | Append a line to `packages/contracts/README.md` and expect exit 1 and `CORE_EDIT`; revert and expect exit 0. Add `notes.txt` at the root, expect `UNCLASSIFIED`. Add `migrations/versions/zzz_status_desk.py`, expect `CORE_EDIT`. Remove the baseline commit, expect exit 2.                                                                                                                                                                           |
| `check_import_boundaries.py` | Add `import domains.cloud` in `packages/mission-core/zz_violation.py`, `from zogo_status_desk import x` in `workers/mission-worker/zz_violation.py`, and a `packages/ui` TypeScript file importing `../../apps/cloud-web/x`; expect `IMPORT_VIOLATION` with the path each time. Add an import of `domains.cloud`, `domains.home` or `zogo_status_desk` to `services/api/app_modules.py` and expect an `IMPORT_VIOLATION` under B1 with no exception. Add an unparsable file and expect exit 2. |
| `new_app.py`                 | Scaffold `scratch_app` into a temporary clone, run its tests with zero failed and zero skipped, run the guard and the import check, assert no placeholder id appears in `GET /api/v1/apps` [R6.4, R6.10].                                                                                                                                                                                                                                               |
| contract suites              | Run each case list against the non-conforming implementation of each kind and expect at least one failed case.                                                                                                                                                                                                                                                                                                                                          |
| `fresh_clone_check.py`       | A repository with an out-of-date `uv.lock` gives exit 1 at `install_py`. A non-empty work directory gives exit 2. A canary database password appears zero times in the Transcript [R8.10, R8.15].                                                                                                                                                                                                                                                       |
| `record_evidence.py`         | JUnit with one failure gives exit 1. JUnit with zero tests gives exit 1. JUnit with one skip gives exit 1. A stale commit gives exit 2. A clean JUnit gives exit 0 and an appended run. The argument parser has no count option [R20.13].                                                                                                                                                                                                               |
| `release_gate.py`            | Build 26 valid entries and expect exit 0, then each of: delete an entry, set a result to `failed`, set `tests_skipped` to 1, lower `tests_executed` below the minimum, change one artifact byte, use a commit with a later change under `packages/`, remove the `ci_windows` run of Z-001, remove the `home` hosted run of Z-003. Each gives exit 1. An unknown field gives exit 2. A stray file in the evidence directory is ignored [R21.13, R21.14]. |
| `check_claims.py`            | Remove the Cloud non-claim sentence, add `guaranteed secure`, add a `Bearer` token in `Demo credentials`, remove the heading `Simulation boundaries`, change the portability level without changing `docs/compatibility.md`; each gives exit 1 [R23.11].                                                                                                                                                                                                |
| `verify_hosted.py`           | Against a local stub deployment: exit 0 on a good stub, exit 1 when the stub accepts `test:alice`, exit 1 when the stub mission ends `failed`, zero canary token occurrences in output, `HostNotAllowed` when a stub redirect points at another host [R13.11].                                                                                                                                                                                          |
| `check_hosting_matrix.py`    | A row verified 30 days ago passes, 31 days ago fails, tomorrow fails, an uncapped row without acknowledgement fails.                                                                                                                                                                                                                                                                                                                                    |
| App loader | `tests/contract/test_app_loader_contract.py`: the `reference_third` fixture distribution and an invalid App_Definition fixture show the group allowlist, `duplicate_app_id` and exit-before-port. `tests/integration/test_app_discovery.py`: Cloud, Home and Status Desk register once each with `services/api/app_modules.py` supplying nothing [R1.15, R1.17, R2.13]. |
| Approval TTL per app | `tests/integration/test_approval_ttl_per_app.py`: 300 for `home`, 900 for `cloud`, the global value for `status_desk` [R10.13]. |
| `check_tenant_registry.py`   | An empty database gives exit 2, a table with no registered test gives exit 1 and names it.                                                                                                                                                                                                                                                                                                                                                              |
| workflow checks              | `test_workflow_pins.py` fails naming file and line for an unpinned `uses:` and for a write permission on a fork-triggered job; `test_workflow_docs.py` fails when a command of the `frontend` or `backend` row is absent from the Validate section [R9.7, R9.9, R9.11].                                                                                                                                                                                 |

The tests in this table are also the evidence for the matching tasks. Each runs with its own marker where an acceptance id applies and with `contract` otherwise.

### Example, integration and end-to-end tests

- **Status Desk flows** [R1.6 to R1.8]: approved publish reaches `succeeded` with one notice row, no decision leaves zero rows until `deadline_exceeded`, a replaced read-back digest gives `verification_failed`.
- **Registration** [R2.13]: start the API with only the Status Desk manifest configured and assert `status_desk` appears in `GET /api/v1/apps` for a Tenant with the installation, and 404 `not_found` for a Tenant without it [R1.12].
- **Database roles** [R4.7 to R4.11, R11]: SQLSTATE `42501` matrices for the three roles, forced RLS patterns on every Status Desk table, storage prefix denial, migration scope diff.
- **Degraded dependencies** [R12.12]: stopped database, model stub returning 503.
- **Restart and resume** [R14]: 12 tests per platform on `ubuntu-latest` and `windows-latest`.
- **Aggregates** [R15 to R19]: idempotency, injection (at least 100 tests, 0 skipped), isolation (at least 60 tests), observability for three apps, security report.
- **Fresh clone and CI wiring**: the `fresh-clone-setup` job on two runners is the test. Workflow structure is asserted statically by the contract tests above.
- **Demo reproducibility** [R24.9]: two seeded runs of each scenario give equal normalised result files.
- **Degraded clock**: all gate and hosting tests inject `today`, so no test depends on the real date.

### Frontend tests

- Vitest for the Status Desk shell states: loading (`role="status"`), empty, error (`role="alert"` with Correlation_ID) and success [PF R17].
- Playwright for the three demo scenarios with `fake` model, Local_Test_Auth, one member and one admin. Home tests carry `@Z-011` and assert the `SIMULATED` banner; Cloud and Status Desk assert none [R22.7].
- `@axe-core/playwright` on each Status Desk route with zero serious or critical violations [R1.11].
- Bundle scan of all three apps for secrets and banned phrases [R10.5, R22.10].

### Applicability notes

Property-based testing is used for the decision logic of the scripts, where inputs vary widely (paths, sources, XML, matrices, registers, text). It is not used for CI workflow wiring, process kills, database grants, deployment documents, runbook prose, UI rendering, or hosted runs, which have fixed inputs or depend on external systems. Those use integration, example, snapshot and smoke tests.

### Evidence and upkeep

Commands: `uv run pytest tests/unit/release_tools`, `uv run pytest tests/contract`, `uv run pytest tests/integration` (needs `ZOGO_TEST_DATABASE_URL`), `uv run pytest -m z004`, `pnpm exec playwright test`. `tasks.md` is rewritten to match this design before any task is marked complete. Each task lists its requirement ids and its verification command. Steps that need a person (CI action SHAs, hosting figures) are marked as human steps. Tested tool versions go to `docs/compatibility.md` [R25.5].

## Resolved Decisions

The user accepted every decision that this design proposed. They are encoded in `requirements.md` and in the sections above. Two items stay with a person (OD-7 and OD-8), and one conflict with platform-foundation is not resolved here (C-1).

### Accepted decisions

| Id   | Decision                                                                                                                                                                                                                                                        | Where it is encoded                                                                                                             |
| ---- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| OD-1 | Apps are discovered through `zogo.apps` entry points read by the platform-foundation App_Loader. Cloud, Home and Status Desk declare theirs in their own `pyproject.toml`. This spec writes no loader, and no app uses `services/api/app_modules.py`.           | PF R8.17 to R8.21, R9.10, R9.11; CS R1.11 to R1.13; HS R1.14; here R1.15, R1.17, R2.13, R2.18; "App registration through entry points" |
| OD-2 | Demo provisioning uses `platform.tenant.is_demo` and the Tenant_Factory (`create_tenant` in `platform_core.tenants`).                                                                                                                                           | PF R14.11 to R14.13; R13.1, R13.2; "Demo provisioning"                                                                          |
| OD-3 | The guard has three path classes, allowed, neutral and core, read from `scripts/reuse_boundary_paths.json`. Neutral is checked before core.                                                                                                                      | R2.1, R2.2, R2.17; "Core-edit guard"                                                                                            |
| OD-4 | The thresholds this spec introduces are accepted as defaults. The table below lists them.                                                                                                                                                                       | `scripts/zogo_release/thresholds.py`, `docs/evidence/acceptance-table.json`                                                      |
| OD-5 | (a) `--commit` may name `HEAD` or an ancestor with only Neutral_Path_Set changes. (b) An Evidence_Run artifact may carry `companions`. (c) `RELEASE-STATUS.md` may name an ancestor of `HEAD` with only neutral changes.                                          | R20.3, R20.5, R20.7, R21.6, R21.16; "Evidence register, recorder, merge and gate"                                                |
| OD-6 | No import exception for Cloud or Home. Rule B1a is reduced to a note about `services/api/app_modules.py`, which B1 scans in full.                                                                                                                               | R3.12; "Import-boundary aggregate check"                                                                                        |
| OD-7 | CI action commit SHAs are recorded by a person with version, source, name and date. The design invents none.                                                                                                                                                    | R9.13; task 11.6                                                                                                                |
| OD-8 | Hosting figures (pause threshold, project limits, quotas) are entered by a person who read the provider terms, with `verified_by`, `verified_on` and `source_url`.                                                                                               | R12.14; task 18.3                                                                                                               |
| D3   | The Status Desk publish tool is registered with `db_writing` equal to `app_status_desk` and writes through `ToolContext.fenced_tx_factory` when the ActionExecutor runs it. The `publishing_disabled` fallback is removed.                                      | R1.4; ME R27; AR Tool_Context; "Status Desk app"                                                                                |
| N-1  | Tool names use underscores and match `^[a-zA-Z0-9_-]{1,64}$`. Permission names and Verification_Rule identifiers keep dots.                                                                                                                                     | R1.16; ME R10.10, R10.11                                                                                                        |
| I-1  | Requesters, approvers, demo accounts and evidence use Identity_Keys (issuer, subject). Test authentication uses the issuer `zogo-local`.                                                                                                                        | R1.6, R13.2, R13.9, R23.4, R23.5, R24.14; ME R29                                                                                |
| T-1  | Approval time-to-live is per app with a ceiling: `ZOGO_APPROVAL_TTL_SECONDS_HOME` 300, `ZOGO_APPROVAL_TTL_SECONDS_CLOUD` 900, other apps the global value.                                                                                                      | R10.3, R10.13, R13.5, R24.14; ME R11.13 to R11.15                                                                               |
| Z-1  | Z-003 keeps its topology requirement. If hosting cannot run one API instance per unit, Z-003 stays failed until the user changes the spec. No silent downgrade.                                                                                                | R10.12; "Deployment units and env separation"                                                                                   |

### Thresholds accepted as defaults (OD-4)

| Threshold                                                                                   | Where               | Origin                                                                                                                       |
| ------------------------------------------------------------------------------------------- | ------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| API p95 at most 500 ms                                                                      | R13.7               | SPEC section 8                                                                                                               |
| Health within 30 seconds, artifacts kept 30 days                                            | R8.6, R9.12         | PF R1.5 and R15.10                                                                                                           |
| Allowlist expiry 90 days                                                                    | R19.4               | PF R15.4                                                                                                                     |
| Live subset of 6 requests, injection corpus of 40                                           | R7.7, R16.3         | AR R19.3 and AR R11                                                                                                          |
| Hosting row maximum age 30 days                                                             | R12.3               | Introduced here. Checked before each release and public demo.                                                                |
| Restore rehearsal within 90 days                                                            | R12.11              | Introduced here.                                                                                                             |
| Hosted evidence within 7 days                                                               | R13.12              | Introduced here.                                                                                                             |
| Security review file within 30 days                                                         | R19.8               | Introduced here.                                                                                                             |
| Keepalive interval at most 50 percent of the pause threshold                                | R12.7               | Introduced here. Leaves room for one missed run.                                                                             |
| 50 requests after 5 warm-ups, 300 s mission poll, 2 s interval                              | R13.5, R13.7        | Introduced here. Confirm the mission deadline default in ME before relying on 300 s.                                         |
| Step timeout 900 s, total 1800 s                                                            | R8.7, R8.8          | Introduced here. The first green run on each runner sets the real values.                                                    |
| Test floors: 60, 40, 15, 15, 20, 20, 10, 15, 8, 48, 12, 10, 6, 300 and 100 injection tests | R20 table, R16.2    | Introduced here. They stop empty or truncated suites and are not a coverage argument. Coverage comes from the tenant registry, the marker registry and the adapter kind list. |
| 12 restart tests per platform                                                               | R14.11              | Derived: 3 mission types times 4 cases.                                                                                      |
| 10 canaries, 10 log records, 12 malicious documents                                         | R18.5, R18.7, R16.5 | Introduced here.                                                                                                             |
| Demo at most 10 minutes, over budget at 1.5 times                                           | R24.10              | Introduced here.                                                                                                             |

### Items that need a person

- **OD-7.** Look up and record the commit SHA of each third-party action in `docs/ci-action-pins.md` with its version, source URL, your name and the date [R9.13].
- **OD-8.** Read each provider's current terms and enter the figures in `docs/hosting-matrix.md` with `verified_by`, `verified_on` and `source_url` [R12.14]. The matrix stays unverified until then, and `check_hosting_matrix.py` fails by design.
- **Probes.** P1 (PostgreSQL 15 or later on each runner), P2 (uv workspace glob), P3 (entry points on Windows) and P4 (pnpm glob) are run and recorded in `docs/compatibility.md` before any version is pinned.

### Script design choices

| Choice                         | Decision                                                                                                              |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| TypeScript import scanning     | A small tokenizer in Python, not `tsc`, so the check needs no Node runtime and runs in the gate.                      |
| XML parsing                    | `defusedxml`. Artifacts come from our own CI, but they are data and the cost is one dependency.                       |
| Percentile method              | Nearest rank, `sorted[ceil(0.95 n) - 1]`, stated in the evidence file.                                                |
| Crash points for restart tests | Test-only database gates, so production code has no fault hook. Depends on ME table names, resolved from the catalog. |
| Where the Redactor comes from  | The platform package. One rule set, imported by the three scripts that handle secrets.                                |

### Upstream cross-reference check

The platform-foundation requirements were read in full against the amended text, and the mission-engine, agent-runtime, cloud-security and home-safety requirements were read at the criteria that this spec cites. Every cited number points at the right subject.

| Reference group                                                                                                                                                                                                                                                                                                                                                    | Result                                                                                                                                                                                       |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| PF R1.1, R1.5, R2.5, R4.2, R4.7, R4.8, R5.1, R6.2, R6.6, R7.4 and R7.7 to R7.9, R8.8, R8.10, R8.17 to R8.21, R9.5, R9.10, R9.11, R10.5, R14.4, R14.8, R14.11 to R14.13, R15, R17.6, R17.8                                                                                                                                                                         | Correct. PF R8.17 to R8.21 and R14.11 to R14.13 are the amendments that resolve OD-1 and OD-2.                                                                                               |
| ME R2.3 to R2.5, R8.7, R10.10, R10.11, R11.13 to R11.15, R16.13, R20.11, R22, R25, R27, R29                                                                                                                                                                                                                                                                       | Correct. The reason `unresolved_action` is in the ME design `state_reason` list and not in the requirements table.                                                                           |
| AR R1.2, R1.3, R1.5, R5, R7.9, R7.10, R7.12 to R7.15, R16, R19.3                                                                                                                                                                                                                                                                                                  | Correct.                                                                                                                                                                                     |
| CS R1.2, R1.11 to R1.15, R2, R15, R17, R19.14, R21, R23                                                                                                                                                                                                                                                                                                            | Correct.                                                                                                                                                                                     |
| HS R1.2, R1.14, R1.15, R3, R4, R5, R6, R11, R13, R14, R16, R18, R19, R20                                                                                                                                                                                                                                                                                           | Correct, except that the HS decision table row A-2 is stale (C-2).                                                                                                                           |
| SPEC sections 8, 9 and 10                                                                                                                                                                                                                                                                                                                                          | Correct.                                                                                                                                                                                     |

### Unresolved conflicts

These need a decision from the user or from the owner of another spec. This spec does not resolve them silently.

- **C-1. PF Requirement 2 criterion 5 against Z-012.** PF R2.5 fails the test suite when a variable required by the per-app naming convention for a discovered app is absent from `.env.example`. `.env.example` is in the Core_Path_Set. Status Desk adds `ZOGO_DATABASE_URL_STATUS_DESK`, `ZOGO_STORAGE_ACCESS_KEY_STATUS_DESK` and `ZOGO_STORAGE_SECRET_KEY_STATUS_DESK`, so either PF R2.5 fails or the Status Desk change set edits a core file and fails R2. Options: (a) PF R2.5 reads per-app names from each app's `docs/deployment/env/<app_id>.api.env.template` instead of `.env.example`; (b) the three names are added to `.env.example` before the Baseline_Commit as an `initial` Core_Change_Record, which weakens the claim that a third app needs no core edit. No task edits `.env.example` until this is decided.
- **C-2. Home approval time-to-live.** The home-safety requirements, decision table row A-2, still says that no per-app approval TTL exists and that one global value applies to both apps. Mission-engine R11.13 to R11.15 define per-app overrides. This spec follows mission-engine. The home-safety text needs an update by its owner.
- **C-3. Status Desk has no deployed Worker.** R10.1 allows `no worker`, but a Mission needs a Worker to run. Status Desk is therefore local and test only: it has no deploy job, no hosted verification and no hosted evidence. If Status Desk is ever hosted it needs a Worker, and R10 needs a change.
- **C-4. Spec edits after the baseline.** `.kiro/specs/` is in the Core_Path_Set and only `.kiro/specs/status-desk/` and the `tasks.md` files are exempt. An edit to this spec's `requirements.md` or `design.md` after the Baseline_Commit is therefore a core edit and needs a Core_Change_Record. Make spec edits before the baseline.

### Notes

- **Lockfile rule precision.** A new third-party dependency that changes how an existing package resolves removes lines and so fails the rule. It then needs a Core_Change_Record. Relax the rule to "no removed lines" only if this friction is too high.
- **Hosted evidence strength.** `verify_hosted.py` output is script-attested. A reviewer cannot confirm that the run happened, and the README "Evidence" section says so.
- **Task evidence format.** `tasks.md` task lines carry `Requirements:` and `Verification:` fields so that `validate_workspace.py` can match them.
