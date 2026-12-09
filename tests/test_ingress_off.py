"""S-201 agents MR B: no nginx Ingress in production, lab.szymonrichert.pl is served by Envoy Gateway.

The 13 Ingresses of namespace agents (11 releases) are switched off in the default environment
only; the local environment keeps its traefik Ingresses. Every chart gates its Ingress on
`ingress.enabled`, except agents-app-connector (`ingress.device.enabled`, `ingress.admin.enabled`).
"""

import pytest

pytestmark = pytest.mark.critical

RELEASES = [
    "agents-history",
    "agents-matrix-connector",
    "agents-mindmap",
    "agents-orchestrator",
    "agents-schedule",
    "agents-taskboard",
    "agents-usage",
    "agents-vault",
    "agents-web",
    "agents-webhook",
]
APP_CONNECTOR = "agents-app-connector"


def _switches(values: dict, release: str) -> list:
    ingress = values.get("ingress", {})
    if release == APP_CONNECTOR:
        return [ingress["device"]["enabled"], ingress["admin"]["enabled"]]
    return [ingress.get("enabled")]


@pytest.mark.parametrize("release", RELEASES + [APP_CONNECTOR])
def test_production_has_no_ingress(layered_values, release):
    values = layered_values(release)
    assert _switches(values, release) == [False] * len(_switches(values, release))
    # No leftover ingress-nginx annotations in the production layer.
    assert not values["ingress"].get("annotations"), release


@pytest.mark.parametrize("release", RELEASES + [APP_CONNECTOR])
def test_local_keeps_traefik_ingress(layered_values, repo_root, release):
    if not (repo_root / "values" / release / "local.yaml").is_file():
        pytest.skip(f"{release} has no local layer")
    values = layered_values(release, "local")
    assert all(_switches(values, release)), release
