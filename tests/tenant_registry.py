"""Registry of cross-tenant negative tests, one entry per ``tenant_id`` table (R6.5, R6.6).

Adding a table with a ``tenant_id`` column without adding an entry here makes both registry
tests fail, naming the table. The offline test (tests/unit) derives the table set from the
migrations and the SQLAlchemy Core metadata. The database test (tests/integration) derives it
from the live catalog. Both use the functions below.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Final

ROOT: Final = Path(__file__).resolve().parents[1]
STATUS_DESK_VERSIONS: Final = ROOT / "apps" / "status-desk" / "domain" / "migrations" / "versions"
TENANT_SCHEMAS: Final = ("platform", "app_cloud", "app_home", "app_status_desk")

_NEGATIVE = "tests/integration/test_tenant_negative_integration.py"
_MISSION_NEGATIVE = "tests/integration/test_mission_engine_db_integration.py"

# Qualified table name -> pytest node id (``<file>::<function>``) of its negative test.
NEGATIVE_TESTS: Final[Mapping[str, str]] = {
    "platform.membership": f"{_NEGATIVE}::test_membership_cross_tenant_negative",
    "platform.app_installation": f"{_NEGATIVE}::test_app_installation_cross_tenant_negative",
    "platform.audit_event": f"{_NEGATIVE}::test_audit_event_cross_tenant_negative",
    "platform.agent_run": f"{_NEGATIVE}::test_agent_run_cross_tenant_negative",
    "platform.tool_invocation": f"{_NEGATIVE}::test_tool_invocation_cross_tenant_negative",
    **{
        f"platform.{table}": f"{_MISSION_NEGATIVE}::test_mission_tables_cross_tenant_negative"
        for table in (
            "mission",
            "mission_task",
            "mission_task_dependency",
            "mission_event",
            "mission_dispatch",
            "mission_required_rule",
            "policy_rule",
            "mission_idempotency",
            "policy_decision",
            "approval",
            "action_intent",
            "action_receipt",
            "evidence_item",
            "verification_check",
        )
    },
    "app_home.home_household": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_zone": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_device": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_sensor": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_device_capability": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_contact": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_reading": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_sensor_state": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_rule_state": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_incident": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_incident_signal": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_simulation": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_sim_device_state": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_sim_receipt": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_containment": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_home.home_rate_window": f"{_NEGATIVE}::test_home_entities_cross_tenant_negative",
    "app_status_desk.component": f"{_NEGATIVE}::test_status_desk_cross_tenant_negative",
    "app_status_desk.notice": f"{_NEGATIVE}::test_status_desk_cross_tenant_negative",
}

_CREATE_TABLE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\.(\w+)\s*\((.*?)\n\s*\)\s*;",
    re.IGNORECASE | re.DOTALL,
)
_TENANT_COLUMN = re.compile(r"^\s*tenant_id\s", re.IGNORECASE | re.MULTILINE)
_OP_CREATE_TABLE = re.compile(
    r'op\.create_table\(\s*[\'"](\w+)[\'"],((?:(?!\bop\.).)*?)schema\s*=\s*[\'"]([^\'"]+)[\'"]',
    re.IGNORECASE | re.DOTALL,
)


def tenant_tables_from_migrations(versions_dir: Path) -> frozenset[str]:
    """Qualified names of tables whose CREATE TABLE body declares a ``tenant_id`` column.

    Scans the text of every migration file, so SQL held in string constants is covered. A table
    created some other way (for example with ``op.create_table``) is not seen here; the database
    variant of the registry test is the backstop for that.
    """
    found: set[str] = set()
    for path in sorted(versions_dir.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in _CREATE_TABLE.finditer(path.read_text(encoding="utf-8")):
            schema, table, body = match.groups()
            if schema in TENANT_SCHEMAS and _TENANT_COLUMN.search(body):
                found.add(f"{schema}.{table}")
        for match in _OP_CREATE_TABLE.finditer(text):
            table, body, schema = match.groups()
            if schema in TENANT_SCHEMAS and re.search(r'["\']tenant_id["\']', body):
                found.add(f"{schema}.{table}")
    return frozenset(found)


def find_unregistered(tables: Iterable[str], registry: Mapping[str, str]) -> list[str]:
    """Tables with no registered negative test, sorted."""
    return sorted(set(tables) - set(registry))


def describe_missing(missing: Iterable[str]) -> str:
    names = ", ".join(sorted(missing))
    return f"tenant_id tables without a cross-tenant negative test: {names}"


def check_registered_tests(registry: Mapping[str, str], root: Path = ROOT) -> list[str]:
    """Problems with registered node ids: missing file, missing function, not integration-marked."""
    problems: list[str] = []
    for table, node_id in sorted(registry.items()):
        file_part, separator, function = node_id.partition("::")
        if not separator or not function or "::" in function:
            problems.append(f"{table}: node id {node_id!r} is not '<file>::<function>'")
            continue
        path = root / file_part
        if not path.is_file():
            problems.append(f"{table}: test file {file_part} does not exist")
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        defined = {
            n.name
            for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
        }
        if function not in defined:
            problems.append(f"{table}: {file_part} has no top-level test function {function}")
        if "pytest.mark.integration" not in ast.unparse(tree):
            problems.append(f"{table}: {file_part} is not marked integration")
    return problems
