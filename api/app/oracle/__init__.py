"""The PolicyEngine-US oracle (#26): golden cases compared with a second calculator.

PolicyEngine-US is AGPL-3.0. It runs only as its own published, unmodified container
(``docker-compose.yml``, profile ``oracle``), and this package talks to it only over HTTP: nothing
here or anywhere in ``api/`` imports it (a test enforces that). It decides nothing, never runs in
production, and reports differences without failing anything. See
docs/architecture/policyengine-oracle.md and docs/licensing.md.
"""
