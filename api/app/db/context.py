"""Keep Postgres in step with the audit context, for row-level security.

Before each statement, the current context is applied as transaction-local settings
(``set_config(..., true)``):

- ``rie.actor``: who is acting (empty when no context is bound, which RLS denies);
- ``rie.purpose``: the purpose of use;
- ``rie.fti``: ``on`` only when the context may read federal tax information;
- ``rie.scope``: whose records it may see, comma-separated (``RecordScope``; empty: nobody's).

Policies (migrations 0010 and 0031) read them through ``rie_has_context()``,
``rie_fti_allowed()`` and ``rie_sees_person(...)``.
The settings are re-applied only when the context differs from what this transaction last
saw, so switching context mid-transaction (``acting_as``) takes effect at the next statement,
and leaving it revokes access just as promptly. The cache is cleared when a transaction begins
and when a savepoint rolls back, because both discard transaction-local settings.

The hook is installed on every engine. It is harmless for the schema owner, which RLS does not
bind.
"""

from typing import Any

from sqlalchemy import Connection, event
from sqlalchemy.engine import Engine

from app.core.audit import context_or_none

SET_CONTEXT = (
    "SELECT set_config('rie.actor', %(actor)s, true), "
    "set_config('rie.purpose', %(purpose)s, true), "
    "set_config('rie.fti', %(fti)s, true), "
    "set_config('rie.scope', %(scope)s, true)"
)
_APPLIED = "rie_context_applied"


def context_settings() -> dict[str, str]:
    ctx = context_or_none()
    if ctx is None:
        return {"actor": "", "purpose": "", "fti": "off", "scope": ""}
    return {
        "actor": ctx.actor_id,
        "purpose": ctx.purpose.value,
        "fti": "on" if ctx.fti_access else "off",
        "scope": ",".join(sorted(ctx.scope)),
    }


def _forget(conn: Connection, *_: Any) -> None:
    conn.info.pop(_APPLIED, None)


event.listen(Engine, "begin", _forget)
event.listen(Engine, "rollback_savepoint", _forget)


# Savepoint control touches no rows. Applying settings just before ROLLBACK TO SAVEPOINT would
# put them inside the savepoint being discarded, so the next real statement applies them.
_SAVEPOINT_CONTROL = ("SAVEPOINT", "RELEASE", "ROLLBACK")


@event.listens_for(Engine, "before_cursor_execute")
def _apply_context(conn: Connection, cursor: Any, statement: str, *_: Any) -> None:
    if statement.lstrip().upper().startswith(_SAVEPOINT_CONTROL):
        return
    wanted = context_settings()
    if conn.info.get(_APPLIED) != wanted:
        cursor.execute(SET_CONTEXT, wanted)
        conn.info[_APPLIED] = wanted
