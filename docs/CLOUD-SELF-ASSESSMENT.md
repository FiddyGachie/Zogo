# ZOGO Cloud self-assessment

This page describes two ways to assess the ZOGO repository itself with ZOGO Cloud. ZOGO imports results produced by tools you run. It does not start those tools from the Cloud app, from CI or from any deployment, and a Cloud route, Tool, Mission type or UI element cannot start the script.

The self-assessment is an opt-in regression check on a real, changing repository. It does not replace the seeded evaluation, and its numbers never feed the evaluation thresholds. A snapshot it writes is not live-provider evidence.

## Path 1: live GitHub repository (manual)

Path 1 connects `https://github.com/FiddyGachie/Zogo` through the `github` provider. `scripts/cloud_self_assess.py` does not drive this path, because the script must not hold a provider token. An operator does it by hand.

1. Create a fine-grained personal access token whose repository access is limited to `FiddyGachie/Zogo` only, with these permissions and no others: `Contents: read` and `Metadata: read`.
2. Put the token in your local `.env` as `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO=...`. The token never goes into a request body, a prompt, a log or a committed file.
3. Add `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO=github` to `ZOGO_CLOUD_CREDENTIAL_REFS` (a comma-separated list; `NAME=github` binds the name to the GitHub provider), then restart the API.
4. In Cloud, open `/repositories` and choose `github`, or press "Use the example repository", which fills provider `github` and `FiddyGachie/Zogo` only. Enter `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO` as the credential variable name and tick the read-only attestation. Fine-grained tokens do not report scopes, so the attestation is your statement that the token is read-only, and ZOGO records it as such.
5. Start an assessment.

Notes:

- The remote default branch can differ from your local working copy. Path 1 assesses the commit that GitHub reports for its default branch, so unpushed or local changes are not in it.
- The token check can only confirm what the provider exposes. Where it cannot confirm the scope, the report carries a limitation and relies on your attestation.
- Status: **not verified live**. Nothing in this repository claims that the `github` provider was checked against the real service. That status changes only after the live-evidence task (task 35) passes and its evidence file is accepted by `scripts/validate_workspace.py`.

## Path 2: offline self-assessment (local working copy)

Path 2 assesses your local working copy through the `local_checkout` provider. It needs no token and is for development only: `ZOGO_ENV` must be `local` or `test`, and the provider reads the checkout the API runs from. `.env` files and generated directories are never read.

### Prerequisites

- `uv` and `pnpm` installed, with the workspace dependencies installed.
- `ZOGO_ENV=local` (or `test`). Any other value makes the script exit with code 2.
- Network access for `pip-audit` and `pnpm audit`. Without it those two steps are `SKIP`.
- The dev stack running with `local_checkout` enabled: `pnpm dev`.
- `ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT` is optional. When empty, the nearest ancestor of the working directory that holds a `.git` entry is used. Never set it in `staging` or `production`.

### Run

```
pnpm dev
pnpm cloud:self-assess
```

`pnpm cloud:self-assess` runs `uv run python scripts/cloud_self_assess.py`. Pass flags after `--`, for example `pnpm cloud:self-assess -- --offline`.

| Flag                | Effect                                                                   |
| ------------------- | ------------------------------------------------------------------------ |
| `--api-url URL`     | API origin. Only `http://127.0.0.1:{port}` or `http://localhost:{port}`. |
| `--offline`         | Skip the two audits that need the network.                               |
| `--skip-pip-audit`  | Skip the Python dependency audit.                                        |
| `--skip-pnpm-audit` | Skip the JavaScript dependency audit.                                    |
| `--skip-ruff`       | Skip the Python security lint (SARIF) step.                              |
| `--write-snapshot`  | Write a dated snapshot to `docs/evidence/` when no step failed.          |
| `--force`           | With `--write-snapshot`, overwrite a snapshot of the same UTC date.      |

### Step statuses

The script prints one line per step with names only, never a token.

| Status | Meaning                                                                                   |
| ------ | ----------------------------------------------------------------------------------------- |
| `PASS` | The step ran and its check held.                                                          |
| `FAIL` | The step ran and its check did not hold, or an import was rejected. The exit code is 1.   |
| `SKIP` | The step did not run or produced nothing to import. A `SKIP` is never reported as `PASS`. |

Exit codes: `0` no `FAIL`, `1` at least one `FAIL`, `2` precondition not met (wrong `ZOGO_ENV`, non-loopback `--api-url`, API down, `local_checkout` disabled).

A scan that is not imported carries one status and a fixed reason. The reason holds no path and no text from the tool.

| Scan status           | Reason codes                                                                                     |
| --------------------- | ------------------------------------------------------------------------------------------------ |
| `skipped`             | `flag_offline`, `flag_skip_pip_audit`, `flag_skip_pnpm_audit`, `flag_skip_ruff`                  |
| `tool_missing`        | `not_installed`, `uv_not_installed`                                                              |
| `offline_unavailable` | `network_unreachable`                                                                            |
| `tool_failed`         | `timeout`, `unusable_output`, `output_not_pip_audit_json`, `uv_export_failed`, `import_rejected` |
| `tool_unsupported`    | `no_sarif_2_1_0_output`                                                                          |
| `format_unrecognised` | `conversion_refused`, `neither_v2_nor_advisories`                                                |

Each tool has a 180-second limit. When a scan is missing, the assessment says so through the `no_scan_imported` limitation instead of inventing a result.

### Files written

- `build/self-assessment/pip-audit.json`, `pnpm-audit.json` and `ruff.json`: the raw tool output. These files can hold advisory text.
- `build/self-assessment/cloud-self-assessment-report.json` and `.md`: a summary with no raw tool output, no token and no absolute path.
- `docs/evidence/cloud-self-assessment-{YYYY-MM-DD}.json`: only with `--write-snapshot`, scrubbed and validated against `docs/evidence/schema/cloud-self-assessment.schema.json`. It records one run and is not cited as live-provider verification.

`build/` is untracked by Git.

### Network use

`pip-audit` and `pnpm audit` query advisory services over the network. Without a connection they end as `SKIP` with `network_unreachable`. The ruff step and the API calls to `127.0.0.1` need no external network.

### Known gaps

- The current `scan-imports` route takes the format as a `format_name` query parameter and the document as the JSON body. It has no `generated_at` parameter, so the time at which a tool ran is kept in the report only and is not stored with the import.
- The API does not yet expose the count of unmatched dependency records, the snapshot commit or the working-tree state to the script. The report lists these as gaps and does not guess them.
- The conversion of the pnpm `advisories` format drops fields that the npm report form needs, and the report lists them as `dropped_fields`. The installed version of each affected package is not part of the converted file.
- The cross-check confirms that every advisory or rule identifier in the risk report also appears in a file the script imported. It does not confirm that a finding is exploitable.
