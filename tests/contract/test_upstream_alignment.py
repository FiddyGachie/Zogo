from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_upstream_alignment() -> None:
    pf = (ROOT / ".kiro/specs/platform-foundation/requirements.md").read_text(encoding="utf-8")
    me = (ROOT / ".kiro/specs/mission-engine/requirements.md").read_text(encoding="utf-8")
    ar = (ROOT / ".kiro/specs/agent-runtime/requirements.md").read_text(encoding="utf-8")
    criteria = {
        "PF app entry points": "THE App_Loader SHALL discover App_Definitions",
        "PF entry point allowlist": "only for group names on the allowlist",
        "PF no arbitrary composition": "SHALL NOT import a module named by a manifest field",
        "PF composition root": "Composition_Root",
        "PF entry point failure": "exit with a non-zero exit code before binding a network port",
        "PF app setting names": "ZOGO_DATABASE_URL_{APP_ID_UPPER}",
        "PF app role names": "zogo_app_{app_id}",
        "PF tenant is_demo": "column `is_demo`",
        "PF tenant factory": "Tenant_Factory",
        "PF seed staging production": "`staging` or `production`",
        "ME fenced tx": "FencedTxFactory",
        "ME identity key": "Identity_Keys",
        "AR Tool_Context": "Tool_Context",
    }
    text = "\n".join((pf, me, ar))
    missing = [name for name, phrase in criteria.items() if phrase not in text]
    assert not missing, "Upstream alignment missing: " + ", ".join(missing)
