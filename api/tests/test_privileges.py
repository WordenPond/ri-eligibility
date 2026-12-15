"""The API's database role can do exactly what app.db.privileges grants, and nothing more."""

import secrets
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.config import get_settings
from app.db import roles
from app.db.privileges import (
    APP_ROLE,
    APP_SEQUENCES,
    OWNER_ONLY_TABLES,
    TABLE_PRIVILEGES,
    TableGrant,
    grant_ddl,
    revoke_ddl,
)
from app.db.session import get_owner_engine
from app.services.audit import default_audit_log
from tests.db_helpers import owner_url

pytestmark = pytest.mark.db

TABLE_PRIVS = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def _tables(session: Session) -> set[str]:
    return set(
        session.scalars(
            text(
                "SELECT CASE n.nspname WHEN 'public' THEN c.relname "
                "ELSE n.nspname || '.' || c.relname END "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname IN ('public', 'fti') AND c.relkind IN ('r', 'p') "
                "AND NOT c.relispartition"
            )
        )
    )


def test_every_table_has_a_privilege_decision(db_session: Session) -> None:
    tables = _tables(db_session) - {t for t in _tables(db_session) if t.startswith("zz_test_")}
    assert tables == set(TABLE_PRIVILEGES) | OWNER_ONLY_TABLES
    assert not set(TABLE_PRIVILEGES) & OWNER_ONLY_TABLES


@pytest.mark.parametrize("role", [APP_ROLE, "current_user"])
def test_live_grants_match_the_spec(db_session: Session, role: str) -> None:
    """Checked for the group role and for the login role the tests (and the API) use."""
    who = db_session.scalar(text("SELECT current_user")) if role == "current_user" else role
    for table in [*TABLE_PRIVILEGES, *OWNER_ONLY_TABLES]:
        spec = TABLE_PRIVILEGES.get(table, TableGrant(select=False))
        expected = {"SELECT": spec.select, "INSERT": spec.insert}
        for priv in TABLE_PRIVS:
            held = db_session.scalar(
                text("SELECT has_table_privilege(:r, :t, :p)"), {"r": who, "t": table, "p": priv}
            )
            assert held is expected.get(priv, False), (who, table, priv)
        columns = db_session.scalars(
            text(
                "SELECT attname FROM pg_attribute WHERE attrelid = CAST(:t AS regclass) "
                "AND attnum > 0 AND NOT attisdropped"
            ),
            {"t": table},
        ).all()
        for column in columns:
            can_update = db_session.scalar(
                text("SELECT has_column_privilege(:r, :t, :c, 'UPDATE')"),
                {"r": who, "t": table, "c": column},
            )
            assert can_update is (column in spec.update_columns), (who, table, column)
    for seq in APP_SEQUENCES:
        assert db_session.scalar(
            text("SELECT has_sequence_privilege(:r, :s, 'USAGE')"), {"r": who, "s": seq}
        )


def test_the_api_role_is_unprivileged_and_owns_nothing(db_session: Session) -> None:
    attrs = db_session.execute(
        text(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication "
            "FROM pg_roles WHERE rolname = current_user"
        )
    ).one()
    assert not any(attrs)
    owned = db_session.scalar(
        text(
            "SELECT count(*) FROM pg_class "
            "WHERE relowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
        )
    )
    assert owned == 0
    assert db_session.scalar(
        text("SELECT pg_has_role(current_user, :r, 'MEMBER')"), {"r": APP_ROLE}
    )


@pytest.mark.parametrize(
    "sql",
    [
        # The purge flag is a session setting anyone can set; only privileges stop the API.
        "SET LOCAL rie.allow_purge = 'on'; TRUNCATE income",
        "SET LOCAL rie.allow_purge = 'on'; DELETE FROM person_name",
        "UPDATE income SET amount = 0",
        "UPDATE person SET created_at = now()",
        "UPDATE audit_event SET actor_id = 'x'",
        "DELETE FROM audit_event",
        "TRUNCATE audit_event",
        "INSERT INTO fact_type (code, version) VALUES ('x', 1)",
        "UPDATE identity_link SET person_id = gen_random_uuid()",
        "SELECT * FROM alembic_version",
        "CREATE TABLE zz_test_sneaky (id int)",
        "SET session_replication_role = replica",
        "ALTER TABLE income DISABLE TRIGGER ALL",
    ],
)
def test_the_api_role_cannot(db_session: Session, sql: str) -> None:
    with pytest.raises(DBAPIError, match=r"permission denied|must be owner"):
        for statement in sql.split("; "):
            db_session.execute(text(statement))
    db_session.rollback()


def test_the_api_role_cannot_drop_audit_partitions(db_session: Session) -> None:
    partition = db_session.scalar(text("SELECT rie_audit_ensure_partition(current_date)"))
    db_session.commit()
    with pytest.raises(DBAPIError, match="must be owner"):
        db_session.execute(text(f"DROP TABLE {partition}"))
    db_session.rollback()


def test_partition_function_is_definer_rights_and_not_public(db_session: Session) -> None:
    secdef, config = db_session.execute(
        text(
            "SELECT prosecdef, proconfig FROM pg_proc WHERE proname = 'rie_audit_ensure_partition'"
        )
    ).one()
    assert secdef and config == ["search_path=public, pg_temp"]
    public_grants = db_session.scalar(
        text(
            "SELECT count(*) FROM pg_proc, aclexplode(proacl) a "
            "WHERE proname = 'rie_audit_ensure_partition' AND a.grantee = 0"
        )
    )
    assert public_grants == 0


def test_the_writers_function_is_definer_rights_and_gives_nothing_without_a_context(
    db_session: Session,
) -> None:
    """It reads past row-level security, so it has to check the context itself (#156)."""
    secdef, config, public = db_session.execute(
        text(
            "SELECT prosecdef, proconfig, "
            "(SELECT count(*) FROM aclexplode(proacl) a WHERE a.grantee = 0) "
            "FROM pg_proc WHERE proname = 'rie_audit_writers'"
        )
    ).one()
    assert (secdef, config, public) == (True, ["search_path=public, pg_temp"], 0)
    row = uuid.uuid4()
    default_audit_log().record(AuditAction.CREATE, "income", [row])
    default_audit_log().record(AuditAction.READ, "income", [other := uuid.uuid4()])
    asked = text("SELECT row_id, actor_id FROM rie_audit_writers(:ids)")
    ids = {"ids": [row, other]}
    assert db_session.execute(asked, ids).all() == [(row, "test-suite")]
    db_session.execute(text("SELECT set_config('rie.actor', '', true)"))
    assert db_session.execute(asked, ids).all() == []
    db_session.rollback()


def test_the_access_history_function_is_definer_rights_and_gives_nothing_without_a_context(
    db_session: Session,
) -> None:
    """It returns whole audit events past row-level security, so it has to check the context
    itself, as the table's policy does (#178)."""
    secdef, config, public = db_session.execute(
        text(
            "SELECT prosecdef, proconfig, "
            "(SELECT count(*) FROM aclexplode(proacl) a WHERE a.grantee = 0) "
            "FROM pg_proc WHERE proname = 'rie_access_history'"
        )
    ).one()
    assert (secdef, config, public) == (True, ["search_path=public, pg_temp"], 0)
    person = uuid.uuid4()
    default_audit_log().record(AuditAction.READ, "income", [], subject_person_ids=[person])
    default_audit_log().record(AuditAction.READ, "income", [], subject_person_ids=[uuid.uuid4()])
    asked = text("SELECT actor_id, subject_person_ids FROM rie_access_history(:p)")
    assert db_session.execute(asked, {"p": person}).all() == [("test-suite", [person])]
    db_session.execute(text("SELECT set_config('rie.actor', '', true)"))
    assert db_session.execute(asked, {"p": person}).all() == []
    db_session.rollback()


def test_grant_ddl_is_exact() -> None:
    assert grant_ddl("t", TableGrant(select=False)) == [
        f"REVOKE ALL ON TABLE t FROM PUBLIC, {APP_ROLE}"
    ]
    assert grant_ddl("t", TableGrant(insert=True, update_columns=("a", "b"))) == [
        f"REVOKE ALL ON TABLE t FROM PUBLIC, {APP_ROLE}",
        f"GRANT SELECT, INSERT ON TABLE t TO {APP_ROLE}",
        f"GRANT UPDATE (a, b) ON TABLE t TO {APP_ROLE}",
    ]
    assert revoke_ddl("t") == f"REVOKE ALL ON TABLE t FROM {APP_ROLE}"


# -- login role setup (python -m app.db.roles) -----------------------------------------------


@pytest.fixture
def login_name() -> Iterator[str]:
    name = f"rie_test_login_{uuid.uuid4().hex[:8]}"
    yield name
    engine = create_engine(owner_url())
    with engine.begin() as conn:
        if conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": name}):
            conn.execute(text(f'DROP OWNED BY "{name}"'))
            conn.execute(text(f'DROP ROLE "{name}"'))
    engine.dispose()


def _connects(name: str, password: str) -> bool:
    host = get_settings().owner_database_url.hosts()[0]
    try:
        with psycopg.connect(
            host=host["host"],
            port=host["port"],
            dbname=get_settings().owner_database_url.path.lstrip("/"),  # type: ignore[union-attr]
            user=name,
            password=password,
            connect_timeout=5,
        ) as conn:
            conn.execute("SELECT count(*) FROM person")
            return True
    except psycopg.OperationalError:
        return False


def test_login_role_is_created_then_updated_with_a_rotated_password(login_name: str) -> None:
    first = 'it\'s; a "tricky" --password' + secrets.token_hex(4)
    second = secrets.token_hex(12)
    engine = create_engine(owner_url())
    with engine.begin() as conn:
        assert roles.ensure_login_role(conn, login_name, first) is True
    assert _connects(login_name, first)
    with engine.begin() as conn:
        assert roles.ensure_login_role(conn, login_name, second) is False
        attrs = conn.execute(
            text(
                "SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, "
                "rolinherit, pg_has_role(rolname, :g, 'MEMBER') FROM pg_roles WHERE rolname = :n"
            ),
            {"n": login_name, "g": APP_ROLE},
        ).one()
    engine.dispose()
    assert tuple(attrs) == (True, False, False, False, False, True, True)
    assert not _connects(login_name, first)
    assert _connects(login_name, second)


def test_login_role_setup_refuses_a_superuser() -> None:
    owner = get_settings().owner_database_url.hosts()[0]["username"]
    engine = create_engine(owner_url())
    with engine.begin() as conn, pytest.raises(roles.RoleSetupError, match="superuser"):
        roles.ensure_login_role(conn, str(owner), "unused")
    engine.dispose()


@pytest.fixture
def role_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    get_settings.cache_clear()
    get_owner_engine.cache_clear()
    yield monkeypatch
    monkeypatch.undo()
    get_settings.cache_clear()
    get_owner_engine.cache_clear()


def _api_url(user: str, password: str) -> str:
    owner = get_settings().owner_database_url
    host = owner.hosts()[0]
    return f"postgresql://{user}:{password}@{host['host']}:{host['port']}{owner.path}"


def _use_api_url(env: pytest.MonkeyPatch, url: str) -> None:
    """Point DATABASE_URL at ``url`` (computed before the change) and reload settings."""
    env.setenv("DATABASE_URL", url)
    get_settings.cache_clear()


def test_cli_creates_the_login_role_from_database_url(
    role_env: pytest.MonkeyPatch, login_name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    password = secrets.token_hex(12)
    _use_api_url(role_env, _api_url(login_name, password))
    assert roles.main() == 0
    assert roles.main() == 0
    out = capsys.readouterr().out
    assert f"API role {login_name} created, member of {APP_ROLE}" in out
    assert f"API role {login_name} updated, member of {APP_ROLE}" in out
    assert password not in out
    assert _connects(login_name, password)


def test_cli_does_nothing_when_the_api_uses_the_owner(
    role_env: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _use_api_url(role_env, str(get_settings().owner_database_url))
    assert roles.main() == 0
    assert "nothing to do" in capsys.readouterr().out


def test_cli_needs_a_password_and_reports_refusals(
    role_env: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _use_api_url(role_env, _api_url("someone", "").replace("someone:@", "someone@"))
    assert roles.main() == 2
    assert "must include the API role's user name and password" in capsys.readouterr().err

    # ensure_login_role's own superuser refusal is tested above; main reports it and exits 1.
    def refuse(*_: object) -> bool:
        raise roles.RoleSetupError("DATABASE_URL names a superuser; the API needs its own role")

    role_env.setattr(roles, "ensure_login_role", refuse)
    _use_api_url(role_env, _api_url("someone", "pw"))
    assert roles.main() == 1
    assert "names a superuser" in capsys.readouterr().err
