# Licensing and the AGPL boundary

This repository is [Apache-2.0](../LICENSE) ([ADR 0003](adr/0003-license-and-data-policy.md)). Every dependency we install, import or distribute has to be compatible with that.

## PolicyEngine-US (AGPL-3.0)

[PolicyEngine-US](https://github.com/PolicyEngine/policyengine-us) and its [household API](https://github.com/PolicyEngine/policyengine-household-api) are licensed under the GNU Affero General Public License v3. We use them only as an **external test oracle** ([ADR 0006](adr/0006-rules-engine.md), [research 05 §A2.3, §A4(5)](research/05-rules-engine-and-compliance.md), [policyengine-oracle.md](architecture/policyengine-oracle.md), #26). The boundary:

- **Their program, unmodified, in its own container.** We run the image PolicyEngine publishes, `ghcr.io/policyengine/policyengine-household-api`, pinned by digest in `docker-compose.yml` and `.github/workflows/ci.yml`. We don't build, patch, fork or copy it, and we don't distribute it. Docker pulls it from PolicyEngine's registry.
- **HTTP only.** Our code sends JSON households to its documented `POST /us/calculate` endpoint and reads the JSON answer. Nothing in `api/` imports a `policyengine` package, and none is in our dependency files. `tests/test_policyengine_oracle.py::test_nothing_imports_policyengine` enforces both.
- **Never in production, never deciding.** It is a test tool: off by default (`POLICYENGINE_ORACLE`), refused by the settings in production, absent from `docker-compose.deploy.yml`, and its answers never become a determination, a notice or a parameter.
- **No copied parameter files.** PolicyEngine's YAML files are AGPL works. Our figures are derived from the primary law and cite it (research 05 §A2.3); a difference the oracle finds is checked against the law, never fixed by copying their value.

**Open: legal opinion (#58).** The research's reading is that running an unmodified AGPL program as a separate process and talking to it at arm's length is aggregation, and leaves this repository's license unaffected. That reading has not been reviewed by counsel. Until #58 is answered, the oracle stays opt-in: the CI job runs only when a maintainer sets the repository variable `POLICYENGINE_ORACLE` to `true`.
