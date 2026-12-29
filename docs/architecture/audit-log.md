# Audit log: who touched whose data, and why

Issue #19. Code: `api/app/core/audit.py` (context), `api/app/services/audit.py` (writer and
verifier), `api/app/models/audit.py`, migration `0008`. Requirements: research 05 §B5.

## What is recorded

One `audit_event` row per action. It records **what and whose, never a value**:

| Column | Holds |
|---|---|
| `actor_id`, `actor_type`, `on_behalf_of` | Who acted: a user, a client service, or this system's own jobs |
| `action` | create, read (sent in a response), update, delete (retraction), search, reveal (decryption), export, print, login, disclose |
| `purpose`, `reason` | Purpose of use. Break-the-glass access needs a reason, enforced in both Python and the database |
| `resource_type`, `resource_ids` | The table and row ids |
| `subject_person_ids` | The people the rows are about (every `*person_id` and `*person_ids` column except `reported_by_person_id`) |
| `data_classes` | PII, PHI, FTI and others: the table's class, plus FTI for IRS-sourced rows, plus the classes of typed attributes |
| `fields` | For reveals and disclosures, which fields (`value:ssn`, `account_number`) |
| `outcome` | success, denied or error |
| `request_id`, `client_ip` | From the request middleware. Behind the deployment's nginx neither comes from the client: nginx drops any `X-Request-ID` the client sent, so the API makes a fresh one, and overwrites `X-Forwarded-For` with the address it saw, which uvicorn takes as `client_ip`. `scripts/smoke.sh` checks both. A load balancer put in front of nginx would need nginx's `real_ip` set to trust only it (#10) |

What triggers an event:

- **Every evidence write.** `EvidenceRepository` records create, update and delete. Person
  creation, merges, identity links and new addresses are recorded too.
- **Every search by identifier,** even with no match.
- **Every decryption:** `reveal_identifier`, `reveal_account_number`, `reveal_document_number`
  and `reveal_policy_number`. Key rotation decrypts internally and is recorded as the update
  it is.
- **Every response carrying personal data.** Routes must call
  `AuditLog.record_disclosure(session, rows, fields)`, as
  [snap-application.md](snap-application.md) does.
  Internal reads used for validation are not disclosures and are not recorded.

`AuditLog.access_history(person_id)` answers "who accessed my record" (accounting of
disclosures). It reads through `rie_access_history`, which can use the index on
`subject_person_ids` ([database-roles.md](database-roles.md)).

## Who used a person's record

`GET /v1/audit/people/{id}/access-history` (`audit:read`: auditors and supervisors;
`app/services/access_history.py`) gives one person's events, newest first.
- **Each event:** when, who, the action, the purpose of use, the reason given for emergency
  access, the table and row ids, the kinds of data, the fields and the outcome. Never a value.
- **Who:** the sign-in's id, and for a member of staff the username from `staff_member`
  ([worker-activity.md](worker-activity.md)). Anyone else has no username: an applicant, an
  auditor, a job of this system's own, even one whose id is the same as a worker's.
- **Merged records** are the same person: the events of every record merged with theirs are
  included, whichever of the numbers is asked for, and `merged_person_ids` lists the others.
- **Paging:** at most 200 events a page (`PAGE`, a design choice). `next_before` is passed back as
  `before` for the next page, and is null on the last one.
- **A number that is not on record** has no events; it is not an error, since the log may hold
  events about an id that never became a record.
- **Each page read is recorded** as a `read` of `audit_event` about the person, with the ids of
  the events shown.

The page is `/access-history` (#48), which asks for the person's number, and
`/access-history/{id}` (`frontend/src/pages/AccessHistoryPage.tsx`). The menu links to it for those
who may read it, and so does a person's page, for a supervisor. Auditors can't open a person's page,
so they need the number. An event about several people doesn't say who the others are, or that there
are any.

## Fail closed

Audited operations raise `AuditContextError` when no `AuditContext` is set. Until sign-in
exists (#18), code sets one explicitly:

```python
with acting_as(AuditContext("renewal-batch", ActorType.SYSTEM, Purpose.ELIGIBILITY_DETERMINATION)):
    ...
```

The `testing` purpose is refused in production. The test suite runs as `test-suite` /
`testing` via an autouse fixture.

## Storage and integrity

- **Separate transactions.** Each event is written in its own short transaction on its own
  connection. A reveal stays recorded even if the caller's transaction rolls back, since the
  data was already seen. A write recorded after its flush is still recorded if its transaction
  later rolls back, so the log errs toward recording attempts.
- **Its own connections.** Those connections come from a pool that requests don't use
  (`get_audit_engine`, `AUDIT_POOL_SIZE`). An event is written while its request still holds a
  connection. When both came from one pool of 15, 15 requests at once held them all, each waited
  for a second one, and they failed after 30 seconds
  ([database-roles.md](database-roles.md#connections)).
- **Append-only.** UPDATE and DELETE are blocked by row triggers (inherited by partitions), and
  TRUNCATE by statement triggers on the parent and on each partition.
- **Hash chain.** The `rie_audit_chain` trigger takes an advisory lock, assigns `seq`, and sets
  `hash = sha256(prev_hash || canonical(row))`. The canonical form is a JSON array rendered in
  UTC. `AuditLog.verify()` (`rie_audit_verify()`) reports rows whose content changed and links
  that broke.
  - It cannot detect removal of the newest rows on its own: anchoring the head outside the
    database is #79.
  - The lock serializes audit writes. That is acceptable at this scale; revisit if audit
    volume makes it a bottleneck.
- **Monthly partitions.** `rie_audit_ensure_partition(month)` creates `audit_event_yYYYYmMM` on
  first use, with UTC month bounds. The writer caches months it has ensured.

## Retention (design)

Audit records are kept **10 years** (ARC-AMPE v1.02 AU-11, 45 CFR 155.1210; research 05 §B6). Retention drops
whole partitions older than 120 months. `DROP` is not blocked by triggers, so it must be
restricted to a dedicated role (#20). Verification skips the link check on the first remaining
row, so dropping old partitions does not show up as tampering.

## Known limits, tracked

- The purge flag (`rie.allow_purge`) can be set by any session today. Role separation is #20.
- Moving the log to a separately permissioned store, and anchoring the chain head, is #79.
