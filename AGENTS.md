# agents-helmfile

Component `agents-helmfile` (generic) of the claude-code-tatara project. Its own tests, `MEMORY.md` and `ROADMAP.md` live here.

Run `mise run test`, `mise run lint` and `mise run fmt` from this directory.

## Releases and names

- Releases: `agents-orchestrator-db` (CNPG), `agents-orchestrator`, `agents-webhook-db`, `agents-webhook`,
  `agents-usage-db`, `agents-usage`, `agents-taskboard-db`, `agents-taskboard`, `agents-history-db`, `agents-history`, `agents-vault-db`, `agents-vault`, `agents-mindmap-db`, `agents-mindmap`, `agents-web`, and `gateway-routes` (HTTPRoutes, SecurityPolicies and BackendTrafficPolicies for Envoy Gateway). The orchestrator's Secrets are `agents-orchestrator-claude`, `-master-key`, `-services`,
  `-proxy` (SSO, from terraform) and `-tls` (cert-manager); its values live in `values/agents-orchestrator/`.
- Namespace `rag` (S-369): `any-rag-database`, `any-rag` (chart through Harbor proxy-ghcr, no `values/common.yaml`: its schema rejects `global`/`imagePullSecrets`) and `routes-rag`, gated by `rag.enabled`. `.hook.sh` applies the global `raw/` files only for namespace agents (the rag releases do not get them). any-rag tenants live in `values/any-rag/common.yaml`.
- The orchestrator's unit is a session (`/api/v1/sessions`, label `agents.szymonrichert.pl/session`).
- Retired with `installed: false` (S-397): `any-sdd-db` and `any-sdd`; sdd.szymonrichert.pl is served from namespace rag (route rag/sdd, another repo).
- Cutover: the retired app release is declared with `installed: false`, the new database imports the old one, and
  the old database release stays declared, hibernated, as the rollback point (README, "Cutover to
  agents-orchestrator").

## Deploy rule

- Deploy only semver-tagged images (X.Y.Z); never a sha tag; a component's main build releases the semver tag before helmfile pins it.
- Enforced by `tests/test_semver_pins.py` (every harbor.szymonrichert.pl/containers image of every installed
  release, under `mise run test`) and `mise run check-pins` (an X.Y.Z pin resolves through git tag vX.Y.Z and its
  checks must be green); both are dependencies of `mise run apply`.

## Secret write scope

- `raw/secret-write-scope.pre.yaml` (ValidatingAdmissionPolicy plus binding, applied by `.hook.sh` at
  presync of any release) limits Secret create, update and delete in namespace agents by name prefix:
  `agents-vault` to `vault-`, `agents-orchestrator-api` to `ps-` and `webhook-`,
  `agents-orchestrator-reconciler` to `agent-`. A service that starts writing a new Secret name needs
  its prefix added there first, or its writes are refused.
- `raw/vault-service-ingress.disabled.yaml` is an opt-in NetworkPolicy for the vault service port; it is
  not applied (see its header). `tests/test_secret_write_scope.py` guards both.
