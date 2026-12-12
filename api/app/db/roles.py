"""``python -m app.db.roles``: create or update the API's login role (run as the schema owner).

The login name and password come from ``DATABASE_URL``; the role is a member of
``app.db.privileges.APP_ROLE`` and nothing else. It is idempotent, so deploys run it every time
(which also rotates the password when ``DATABASE_URL`` changes). Passwords are never printed.
"""

import sys

from psycopg import sql
from sqlalchemy import Connection, text

from app.core.config import get_settings
from app.db.privileges import APP_ROLE
from app.db.session import get_owner_engine

LOGIN_ATTRIBUTES = "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION INHERIT"


class RoleSetupError(Exception):
    pass


def ensure_login_role(conn: Connection, user: str, password: str) -> bool:
    """Create or update ``user`` as a login member of APP_ROLE. Returns True if created."""
    exists = conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :u"), {"u": user})
    if not exists:
        stmt = sql.SQL("CREATE ROLE {} " + LOGIN_ATTRIBUTES + " PASSWORD {}")
    else:
        is_super = conn.scalar(
            text("SELECT rolsuper FROM pg_roles WHERE rolname = :u"), {"u": user}
        )
        if is_super:
            raise RoleSetupError("DATABASE_URL names a superuser; the API needs its own role")
        stmt = sql.SQL("ALTER ROLE {} " + LOGIN_ATTRIBUTES + " PASSWORD {}")
    database = str(conn.scalar(text("SELECT current_database()")))
    for statement in (
        stmt.format(sql.Identifier(user), sql.Literal(password)),
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(database), sql.Identifier(user)
        ),
        sql.SQL("GRANT {} TO {}").format(sql.Identifier(APP_ROLE), sql.Identifier(user)),
    ):
        _run(conn, statement)
    return not exists


def _run(conn: Connection, statement: sql.Composed) -> None:
    """Role DDL takes no bind parameters, so it is composed with psycopg's quoting instead."""
    raw = conn.connection.dbapi_connection
    conn.exec_driver_sql(statement.as_string(raw))  # type: ignore[arg-type]


def main() -> int:
    settings = get_settings()
    api = settings.database_url.hosts()[0]
    owner = settings.owner_database_url.hosts()[0]
    if api["username"] == owner["username"]:
        print("API uses the owner role (MIGRATION_DATABASE_URL unset or equal); nothing to do")
        return 0
    if not api["username"] or not api["password"]:
        print("DATABASE_URL must include the API role's user name and password", file=sys.stderr)
        return 2
    try:
        with get_owner_engine().begin() as conn:
            created = ensure_login_role(conn, api["username"], api["password"])
    except RoleSetupError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"API role {api['username']} {'created' if created else 'updated'}, member of {APP_ROLE}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
