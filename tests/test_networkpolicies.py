"""Production NetworkPolicies (raw/networkpolicies.pre.yaml, S-201 Task 21).

Envoy Gateway authenticates lab and sets the identity headers, so the user port of every pod
behind the shared login admits only the Envoy proxy pods; the other listeners stay open to
namespace agents. The selectors and ports are checked against the default-environment render,
so a renamed label or a new container port fails here instead of silently dropping traffic.
"""

import os
import re
import shutil
import subprocess

import pytest
import yaml

POLICIES = "raw/networkpolicies.pre.yaml"
ENVOY = {
    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "envoy-gateway-system"}},
    "podSelector": {
        "matchLabels": {"app.kubernetes.io/name": "envoy", "app.kubernetes.io/component": "proxy"}
    },
}
AGENTS_NS = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "agents"}}}
# The oauth2-proxy sidecar port, Envoy's backend while the admission annotations stay on.
SIDECAR = 4180
# Deployments behind the lab-sso shared login (the 11 SSO HTTPRoute backends).
SSO_PODS = {
    "agents-app-connector-admin",
    "agents-history-api",
    "agents-matrix-connector-api",
    "agents-mindmap-web",
    "agents-orchestrator-api",
    "agents-schedule-api",
    "agents-taskboard-web",
    "agents-usage-api",
    "agents-vault-web",
    "agents-web",
    "agents-webhook-api",
}
OUTPUT_DIR = re.compile(r"^helmfile\.yaml-[0-9a-f]+-(?P<release>.+)$")


@pytest.fixture(scope="module")
def default_pods(repo_root, tmp_path_factory) -> dict[str, dict]:
    """Deployment name -> pod template of `helmfile -e default template`."""
    if shutil.which("helmfile") is None:
        pytest.fail("helmfile is not on PATH (run under `mise exec`/`mise run`)")
    out = tmp_path_factory.mktemp("default-render")
    env = {k: v for k, v in os.environ.items() if not k.startswith("KUBERNETES_SERVICE_")}
    env["KUBECONFIG"] = "/dev/null"
    proc = subprocess.run(  # noqa: PLW1510
        ["helmfile", "-f", "helmfile.yaml.gotmpl", "-e", "default", "template"]
        # gateway-routes renders no pods; its own test pins the chart.
        + ["--selector", "name!=gateway-routes", "--skip-deps", "--output-dir", str(out)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, f"helmfile -e default template failed:\n{proc.stderr}"
    pods = {}
    for rel_dir in out.iterdir():
        assert OUTPUT_DIR.match(rel_dir.name), rel_dir.name
        for path in rel_dir.rglob("*.yaml"):
            for doc in yaml.safe_load_all(path.read_text()):
                if isinstance(doc, dict) and doc.get("kind") in ("Deployment", "StatefulSet"):
                    pods[doc["metadata"]["name"]] = doc["spec"]["template"]
    return pods


@pytest.fixture(scope="module")
def policies(repo_root) -> list[dict]:
    text = (repo_root / POLICIES).read_text()
    # Production only: .hook.sh skips the file in the local environment.
    assert text.splitlines()[0] == "# agents-local: skip"
    return [d for d in yaml.safe_load_all(text) if isinstance(d, dict)]


def test_policies_are_agents_networkpolicies(policies):
    assert {(p["kind"], p["metadata"]["namespace"]) for p in policies} == {
        ("NetworkPolicy", "agents")
    }


@pytest.mark.needs_sops_key
def test_networkpolicies_select_rendered_pods(policies, default_pods):
    selected = set()
    for policy in policies:
        name = policy["metadata"]["name"]
        selector = policy["spec"]["podSelector"]["matchLabels"]
        matched = {
            pod: tpl
            for pod, tpl in default_pods.items()
            if selector.items() <= (tpl["metadata"].get("labels") or {}).items()
        }
        assert len(matched) == 1, f"{name} selects {sorted(matched)}"
        ((pod, tpl),) = matched.items()
        selected.add(pod)
        ports = {
            p["name"]: p["containerPort"]
            for c in tpl["spec"]["containers"]
            for p in c.get("ports", [])
        }
        envoy_rule, *rest = policy["spec"]["ingress"]
        assert envoy_rule["from"] == [ENVOY], name
        assert [p["port"] for p in envoy_rule["ports"]] == [ports["http"], SIDECAR], name
        others = sorted(port for port_name, port in ports.items() if port_name != "http")
        if others:
            (agents_rule,) = rest
            assert agents_rule["from"] == [AGENTS_NS], name
            assert sorted(p["port"] for p in agents_rule["ports"]) == others, name
        else:
            assert rest == [], name
    assert selected == SSO_PODS
