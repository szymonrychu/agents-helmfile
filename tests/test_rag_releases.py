"""The any-rag releases of namespace rag (S-369): adopted from hand-managed helm releases."""

import pytest
import yaml

pytestmark = pytest.mark.critical

RELEASES = {
    "any-rag-database": ("cnpg/cluster", "0.9.0"),
    "any-rag": ("oci://harbor.szymonrichert.pl/proxy-ghcr/szymonrychu/charts/any-rag", "0.10.1"),
    "routes-rag": ("oci://harbor.szymonrichert.pl/charts/gateway-routes", "0.3.0"),
}


@pytest.fixture(scope="module")
def releases(repo_root):
    doc = yaml.safe_load((repo_root / "helmfile.yaml.gotmpl").read_text())
    return {r["name"]: r for r in doc["releases"]}


@pytest.mark.parametrize("name", sorted(RELEASES))
def test_release_declared_in_namespace_rag(releases, name):
    chart, version = RELEASES[name]
    rel = releases[name]
    assert rel["namespace"] == "rag"
    assert rel["chart"] == chart
    assert rel["version"] == version
    assert rel["condition"] == "rag.enabled"


def test_rag_enabled_in_production_only(repo_root):
    default = yaml.safe_load((repo_root / "environments" / "default.yaml").read_text())
    assert default["rag"]["enabled"] is True
    local = (repo_root / "environments" / "local.yaml.gotmpl").read_text()
    assert "rag:\n  enabled: false" in local


def test_any_rag_tenants(layered_values):
    tenancy = layered_values("any-rag")["config"]["tenancy"]
    tenants = {t["name"]: t for t in tenancy["tenants"]}
    assert tenancy["default_tenant"] == "default"
    assert set(tenants) == {"default", "mtg", "agents"}
    assert tenants["default"]["groups"] == ["rag-users"]
    agents = tenants["agents"]
    # rag-users is granted too, so the owner can select the agents tenant.
    assert agents["groups"] == ["rag-agents", "rag-users"]
    assert agents["access"] == {
        "admins": ["rag-agents", "rag-users"],
        "rules": [
            {
                "collection": "*",
                "path": "**",
                "read": ["rag-agents", "rag-users"],
                "write": ["rag-agents", "rag-users"],
            }
        ],
    }


def test_any_rag_keeps_embedder_and_secrets_by_reference(layered_values):
    values = layered_values("any-rag")
    assert values["config"]["embedders"]["qwen3"]["model"] == "embedding"
    assert set(values["secretEnv"]) == {"databaseUrl", "uiSessionKey"}
    for ref in values["secretEnv"].values():
        assert set(ref) == {"secretName", "key"}


def test_any_rag_deployment_patched_with_regcred(releases):
    patches = releases["any-rag"]["strategicMergePatches"]
    deploy = [
        p for p in patches if p["kind"] == "Deployment" and p["metadata"]["name"] == "any-rag"
    ]
    assert len(deploy) == 1
    assert deploy[0]["spec"]["template"]["spec"]["imagePullSecrets"] == [{"name": "regcred"}]
