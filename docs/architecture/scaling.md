# Several copies of the API and the web app

Any copy of our containers can be stopped, added or replaced while people work (ADR 0004, #411).
This is what makes that true, how many copies there can be, and what a real deployment still has
to bring.

## Trying it

```sh
make deploy-local   # Compose: two copies of api and web behind a load balancer (API_COPIES, WEB_COPIES)
make k8s-local      # the Kubernetes manifests on a throwaway cluster (k3s), http://localhost:8090
make k8s-check      # the smoke checks there; then copies stopped, added and replaced under load
make k8s-down       # delete that cluster
make load-test-copies   # after make load-test: what 1, 2 and 4 copies of the API gain
```

`k8s-local` needs only Docker: the cluster is one container, and `kubectl` is inside it. Synthetic
data only.

## What a copy may keep

Nothing that another copy or a later request needs. Sign-in is a token. Drafts, the limits on
tries, filings and Social Security numbers, and everything else are in PostgreSQL, and row-level
security's settings last one transaction. What a process does keep (settings, the sign-in service's
keys, audit events written together) can be lost or be different in each copy without harm.

## Stopping, starting, and who is asked

- **`/healthz`** says that the process answers. It asks nothing else, so a database that is down never
  makes Kubernetes restart every copy.
- **`/readyz`** asks the database, on a thread and a connection of its own (`get_readiness_engine`),
  and gives up after 2 seconds. **Neither check may wait for a worker thread or for the requests'
  connections:** a busy copy would look dead, and be stopped when it is needed most.
- **Stopping:** a copy in Kubernetes has 15 seconds for the others to stop sending it requests before
  it is told to stop (`preStop`). On a busy machine that took up to 7, and with 5 seconds some
  connections were cut. Then it finishes those under way, for up to 60 seconds, as long as nginx waits.
- **Starting:** a copy of web gets no requests until it has reached the API once (`startupProbe`). The
  network policy that lets it do so takes effect a moment after it starts: without this check, its first
  requests were refused (502). It asks only at the start, so web goes on when the API is down.
- **nginx** looks up the names of the API and the sign-in service every 5 seconds, so it finds copies
  that come and go. When a copy can't be reached it asks another, but never repeats a POST the API may have begun.
- **Compose has no such order.** Docker takes a stopped copy's address away at once, and for up to 5
  seconds nginx still tries it: on 2026-12-29, 10 of 1,037 requests failed when a copy was stopped. The promise that
  users notice nothing is Kubernetes'.

## Connections

PostgreSQL limits how many connections there are in all, and that limits the copies:

> connections of a process × most copies × 2 ≤ `max_connections` − 3 − 15

- **Of a process:** `DB_POOL_SIZE` + `DB_MAX_OVERFLOW` + `AUDIT_POOL_SIZE` + 1 for `/readyz`
  (`Settings.db_connections_per_process`). The manifests set 4 + 3 + 2 + 1 = **10**. A copy is one process.
- **× 2:** while a new version starts, the old copies may still be finishing.
- **3** are PostgreSQL's own for its superuser, and **15** are left for migrations, batch jobs and
  people looking into something.

With PostgreSQL's default of 100 that makes 80 ≤ 82, so **at most 4 copies**
(`maxReplicas`). `scripts/report/test_k8s.py` fails when the manifests no longer fit. For more copies raise
`max_connections` first, then `maxReplicas`.

**No connection pooler (PgBouncer).** The sum fits without one, and it would be one more part that
sees everything. Should a deployment ever need one: the context for row-level security is set for
one transaction, so sharing connections by transaction should keep it apart. That hasn't been
tested, nor have prepared statements, which `psycopg` makes by itself. Test both, and the audit
log, before using one.

## The user's address

The audit log records it, so nobody may be able to make it up:

1. A load balancer tells web who the user is, in `X-Forwarded-For`.
2. web believes that only from the addresses in **`TRUSTED_PROXIES`** (addresses or ranges, with spaces
   between them), and doesn't start when one isn't an address or would be everyone. From anyone else the
   header is ignored.
3. web tells the API, replacing the header. The API believes whoever asks it, so **nothing but web
   may reach the API**: Compose publishes no port of it, and Kubernetes has a network policy.
   A cluster whose network ignores policies isn't safe to use; `make k8s-check` tries it.

`scripts/smoke.sh` sends a forged header and reads the audit log, behind the load balancer of Compose.

## What was tried

On 2026-12-29 and 31, on the throwaway cluster: the 26 smoke checks; one copy of the API deleted, one added and all
replaced, web's too, twice, with 3,544 requests meanwhile and none failed (before the checks at the start
and stop of a copy described above, up to 8 of some 1,750 did); the audit log's chain whole after it; a pod
that can reach web but not the API; and the autoscaler, with its target lowered, adding copies up to 4
and no further. **What more copies gain in speed isn't known yet**
([load-test.md](load-test.md#several-copies-of-the-api-2026-12-29-the-gain-isnt-known-yet)).

## Migrations

`scripts/k8s-apply.sh OVERLAY` applies the settings, runs the migrations to their end, and only
then starts new copies, one at a time. When the migrations fail, the old version goes on running.

So for some minutes **the old version works on the new database. A migration has to allow that:**

- Add, never rename or remove, in the same version that stops using something. Removing comes in
  a later version, when no copy that uses it is left.
- A new column is nullable or has a default. A new constraint must accept what the old version writes.
- On a big table, build an index `CONCURRENTLY`: any other way, nobody can write to it meanwhile.

If a change can't be made that way, stop the old version first and tell people when.

## What an operator adds

`deploy/k8s/base` has nothing of any provider. An overlay (`deploy/k8s/local` is the example) brings:

| What | How |
|---|---|
| Images | Your registry's names, as `k8s-apply.sh`'s second and third arguments or kustomize `images` |
| Settings | The rest of the `api` settings (`app/core/config.py`): the sign-in service, the office named in notices. Without them the API doesn't start in production |
| `MIGRATION_DATABASE_URL` in the `api` settings | The owner's name **without its password**: production checks that the API isn't the owner |
| Secrets | `api` (`DATABASE_URL`, `SECRET_KEY`, `PII_KEYS`, `PII_ACTIVE_KEY_ID`, `BLIND_INDEX_KEY`) and `migrate` (`MIGRATION_DATABASE_URL` with the password). Never in a repository |
| PostgreSQL | With failover, backups and tested restores |
| The way in | An ingress or load balancer with TLS, named in `TRUSTED_PROXIES`. Its log must leave out the paths under `/api/`: one can hold the random key of an application draft (`deploy/compose/edge.conf` is an example) |
| Encryption inside the cluster | web, the API and PostgreSQL talk without TLS unless you add it (SC-8, research 05 part B) |
| Outgoing connections | A policy that allows only the database and the sign-in service (SC-7). Their addresses are yours |
| Metrics | The cluster's metrics server. Without one there are two copies of each and no automatic scaling |

`AUTH_UPSTREAM` (web's settings) is the sign-in service that web shows at `/auth`, over HTTP.
