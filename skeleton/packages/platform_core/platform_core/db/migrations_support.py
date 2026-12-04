"""Helpers for Alembic ``env.py`` and the initial migration (task 4.2).

Role passwords come from ``ZOGO_DB_PASSWORD_*`` environment variables at migration time. They are
sent to the server only as a bound parameter of ``set_config`` and applied by a server-side
``DO`` block, so no password appears in a migration file, in generated SQL, or in an exception
message.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from urllib.parse import quote

from sqlalchemy import Connection, text
from sqlalchemy.engine import make_url

from platform_core.db.engine import DatabaseConfigError, normalize_database_url

MIGRATION_URL_VARIABLE = "ZOGO_MIGRATION_DATABASE_URL"
DROP_ROLES_VARIABLE = "ZOGO_MIGRATION_DROP_ROLES"
VERSION_TABLE_SCHEMA = "zogo_migrations"

# Login-capable application roles and the variable holding each password.
ROLE_PASSWORD_VARIABLES: Mapping[str, str] = {
    "zogo_platform": "ZOGO_DB_PASSWORD_PLATFORM",
    "zogo_app_cloud": "ZOGO_DB_PASSWORD_CLOUD",
    "zogo_app_home": "ZOGO_DB_PASSWORD_HOME",
}
PASSWORD_PLACEHOLDER = "<password>"  # noqa: S105
_PASSWORD_SETTING = "zogo.migration_password"  # noqa: S105


def resolve_migration_url(environ: Mapping[str, str]) -> str:
    """Return the normalised (``postgresql+psycopg://``) migration URL from ``environ``.

    There is no fallback. A missing or empty variable, or a URL with no host or no user, raises
    ``DatabaseConfigError`` naming the variable only, never its value. Refusing a URL without a
    host matters because libpq would silently connect to localhost instead.
    """
    raw = environ.get(MIGRATION_URL_VARIABLE, "").strip()
    if not raw:
        raise DatabaseConfigError(MIGRATION_URL_VARIABLE, "is required and is not set")
    normalized = normalize_database_url(raw, variable=MIGRATION_URL_VARIABLE)
    parsed = make_url(normalized)
    if not parsed.host:
        raise DatabaseConfigError(MIGRATION_URL_VARIABLE, "must include a host")
    if not parsed.username:
        raise DatabaseConfigError(MIGRATION_URL_VARIABLE, "must include a user name")
    return normalized


def describe_target(url: str) -> str:
    """Non-secret summary of a URL (host, port, database, user). Never includes the password."""
    parsed = make_url(url)
    return (
        f"host={parsed.host} port={parsed.port} database={parsed.database} "
        f"user={parsed.username} password_set={parsed.password is not None}"
    )


def read_role_passwords(environ: Mapping[str, str]) -> dict[str, str]:
    """Return ``{role: password}`` for each password variable that is set and non-empty."""
    found: dict[str, str] = {}
    for role, variable in ROLE_PASSWORD_VARIABLES.items():
        value = environ.get(variable, "")
        if value.strip():
            found[role] = value
    return found


LOCK_TIMEOUT_VARIABLE = "ZOGO_MIGRATION_LOCK_TIMEOUT_MS"
STATEMENT_TIMEOUT_VARIABLE = "ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS"


def migration_timeout_statements(environ: Mapping[str, str]) -> list[str]:
    """``SET`` statements for the migration connection; empty when neither variable is set.

    Values are whole milliseconds (``0`` disables, as in PostgreSQL). A malformed value raises
    ``DatabaseConfigError`` naming the variable, so nothing untrusted reaches the SQL text.
    """
    statements: list[str] = []
    for variable, setting in (
        (LOCK_TIMEOUT_VARIABLE, "lock_timeout"),
        (STATEMENT_TIMEOUT_VARIABLE, "statement_timeout"),
    ):
        raw = environ.get(variable, "").strip()
        if not raw:
            continue
        if not raw.isascii() or not raw.isdigit():
            raise DatabaseConfigError(variable, "must be a whole number of milliseconds")
        statements.append(f"SET {setting} = {int(raw)}")
    return statements


def drop_roles_requested(environ: Mapping[str, str]) -> bool:
    """True only when ``ZOGO_MIGRATION_DROP_ROLES`` is exactly ``1``."""
    return environ.get(DROP_ROLES_VARIABLE, "") == "1"


STATUS_DESK_ROLE = "zogo_app_status_desk"
STATUS_DESK_PASSWORD_VARIABLE = "ZOGO_DB_PASSWORD_STATUS_DESK"  # noqa: S105
STATUS_DESK_PASSWORD_VARIABLES: Mapping[str, str] = {
    STATUS_DESK_ROLE: STATUS_DESK_PASSWORD_VARIABLE,
}


def read_status_desk_passwords(environ: Mapping[str, str]) -> dict[str, str]:
    """Return ``{role: password}`` for the Status Desk role when its variable is non-blank."""
    value = environ.get(STATUS_DESK_PASSWORD_VARIABLE, "")
    return {STATUS_DESK_ROLE: value} if value.strip() else {}


def apply_role_passwords(
    connection: Connection,
    passwords: Mapping[str, str],
    *,
    allowed_roles: Collection[str] = tuple(ROLE_PASSWORD_VARIABLES),
) -> list[str]:
    """Set LOGIN and the password of each listed role. Returns the role names that were set.

    The password travels as a bound parameter of ``set_config`` (transaction-local) and is read
    back inside a ``DO`` block, because ``ALTER ROLE ... PASSWORD`` cannot take a bind parameter.
    Role names must be in ``allowed_roles`` (a fixed, code-defined set). Only ``LOGIN`` and
    ``PASSWORD`` are ever altered. A blank password is refused before and inside the server.
    Error messages name the role, never the value.
    """
    for role, password in passwords.items():
        if role not in allowed_roles:
            raise ValueError(f"unknown application role {role!r}")
        if not password.strip():
            raise ValueError(f"refusing an empty password for role {role!r}")
    applied: list[str] = []
    for role, password in passwords.items():
        connection.execute(
            text("SELECT set_config(:name, :value, true)"),
            {"name": _PASSWORD_SETTING, "value": password},
        )
        connection.execute(
            text(
                "DO $zogo$ BEGIN "
                f"IF btrim(current_setting('{_PASSWORD_SETTING}')) = '' THEN "
                "RAISE EXCEPTION 'refusing an empty role password'; END IF; "
                "EXECUTE format('ALTER ROLE %I LOGIN PASSWORD %L', "
                f"'{role}', current_setting('{_PASSWORD_SETTING}')); END $zogo$"
            )
        )
        connection.execute(text("SELECT set_config(:name, '', true)"), {"name": _PASSWORD_SETTING})
        applied.append(role)
    return applied


def existing_roles(connection: Connection, roles: Collection[str]) -> set[str]:
    """Names from ``roles`` that exist in ``pg_roles``."""
    if not roles:
        return set()
    rows = connection.execute(
        text("SELECT rolname::text FROM pg_roles WHERE rolname::text = ANY(:names)"),
        {"names": sorted(roles)},
    )
    return {str(row[0]) for row in rows}


def sync_role_passwords(
    connection: Connection,
    passwords: Mapping[str, str],
    *,
    allowed_roles: Collection[str],
) -> list[str]:
    """Idempotently apply every non-blank password whose role exists. Returns role names set.

    Runs on every online upgrade, including when the database is already at head. Roles that do
    not exist and blank passwords are skipped; unknown roles raise ``ValueError``.
    """
    candidates = {role: pw for role, pw in passwords.items() if pw.strip()}
    for role in candidates:
        if role not in allowed_roles:
            raise ValueError(f"unknown application role {role!r}")
    present = existing_roles(connection, candidates)
    selected = {role: pw for role, pw in candidates.items() if role in present}
    return apply_role_passwords(connection, selected, allowed_roles=allowed_roles)


PROVIDER_ROLES: tuple[str, ...] = ("anon", "authenticated", "service_role")
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


def _sql_array(names: Sequence[str]) -> str:
    for name in names:
        if not _IDENTIFIER.fullmatch(name):
            raise ValueError(f"unsafe SQL identifier {name!r}")
    if not names:
        return "ARRAY[]::text[]"
    return "ARRAY[" + ", ".join(f"'{name}'" for name in names) + "]"


def revoke_provider_access_sql(
    schema: str, *, tables: Sequence[str] = (), functions: Sequence[str] = ()
) -> str:
    """Return a ``DO`` block that revokes PUBLIC and provider-role privileges on named objects.

    Never uses ``ALL ... IN SCHEMA``: that form fails with ``permission denied`` as soon as one
    object in the schema has a different owner (for example a SECURITY DEFINER function whose
    owner was changed). The block touches only the listed tables and functions of ``schema``, and
    only those still owned by the migration role (``current_user``), so it never needs a grant
    option it does not hold. Provider roles (``anon``, ``authenticated``, ``service_role``) are
    revoked only when they exist. PUBLIC is revoked on the functions only; tables carry no PUBLIC
    privilege by default.
    """
    for identifier in (schema, *PROVIDER_ROLES):
        if not _IDENTIFIER.fullmatch(identifier):
            raise ValueError(f"unsafe SQL identifier {identifier!r}")
    table_names = _sql_array(tables)
    function_names = _sql_array(functions)
    # Identifiers are validated against _IDENTIFIER above; nothing else is interpolated.
    function_query = (
        "SELECT format('%I.%I(%s)', n.nspname, p.proname, "  # noqa: S608
        "pg_get_function_identity_arguments(p.oid)) "
        "FROM pg_proc AS p JOIN pg_namespace AS n ON n.oid = p.pronamespace "
        f"WHERE n.nspname = '{schema}' AND p.proname = ANY ({function_names}) "
        "AND pg_get_userbyid(p.proowner)::text = current_user::text"
    )
    table_query = (
        "SELECT format('%I.%I', n.nspname, c.relname) "  # noqa: S608
        "FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace "
        f"WHERE n.nspname = '{schema}' AND c.relname = ANY ({table_names}) "
        "AND c.relkind IN ('r', 'p', 'v', 'm') "
        "AND pg_get_userbyid(c.relowner)::text = current_user::text"
    )
    providers = ", ".join(f"'{role}'" for role in PROVIDER_ROLES)
    return f"""
DO $zogo$
DECLARE
  r text;
  obj text;
BEGIN
  FOR obj IN {function_query} LOOP
    EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', obj);
  END LOOP;
  FOREACH r IN ARRAY ARRAY[{providers}] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      FOR obj IN {table_query} LOOP
        EXECUTE format('REVOKE ALL ON TABLE %s FROM %I', obj, r);
      END LOOP;
      FOR obj IN {function_query} LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I', obj, r);
      END LOOP;
    END IF;
  END LOOP;
END
$zogo$
"""  # noqa: S608


def derive_role_url(migration_url: str, role: str, password: str | None = None) -> str:
    """Derive an application role URL from the migration URL.

    Keeps scheme, host, port, database and query. A session-pooler style user
    ``<user>.<project-ref>`` becomes ``<role>.<project-ref>``; a user without a dot becomes
    ``<role>``. With ``password=None`` the password is the literal ``<password>`` placeholder
    (a proposal to print). With a password it is percent-encoded into the URL, so the result
    carries a secret and must never be printed or logged. Confirm the user-name form with your
    provider by connecting once.
    """
    url = make_url(migration_url.replace("postgres://", "postgresql://", 1))
    user = url.username or ""
    _, dot, suffix = user.partition(".")
    new_user = f"{role}{dot}{suffix}" if dot else role
    marker = "__PW__"
    rendered = url.set(username=new_user, password=marker).render_as_string(hide_password=False)
    replacement = PASSWORD_PLACEHOLDER if password is None else quote(password, safe="")
    return rendered.replace(marker, replacement, 1)
