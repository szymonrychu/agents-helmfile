"""any-sdd release shape (S-370): gated, Postgres from the CNPG Secret, OIDC without tenants."""

import re

import pytest
import yaml

pytestmark = pytest.mark.critical


@pytest.fixture(scope="module")
def releases(repo_root):
    doc = yaml.safe_load((repo_root / "helmfile.yaml.gotmpl").read_text())
    return {r["name"]: r for r in doc["releases"]}


@pytest.fixture(scope="module")
def values(layered_values):
    return layered_values("any-sdd")


def test_releases_gated_and_ordered(releases, repo_root):
    assert releases["any-sdd-db"]["condition"] == "anySdd.enabled"
    assert releases["any-sdd"]["condition"] == "anySdd.enabled"
    assert releases["any-sdd"]["needs"] == ["agents/any-sdd-db"]
    default = yaml.safe_load((repo_root / "environments/default.yaml").read_text())
    assert default["anySdd"]["enabled"] is True
    local = (repo_root / "environments/local.yaml.gotmpl").read_text()
    assert re.search(r"^anySdd:\s*\n\s+enabled:\s*false\b", local, re.MULTILINE)


def test_chart_and_image_are_one_release(releases, values):
    chart = releases["any-sdd"]["chart"]
    assert chart == "oci://harbor.szymonrichert.pl/proxy-ghcr/szymonrychu/charts/any-sdd"
    assert releases["any-sdd"]["version"] == values["image"]["tag"]
    assert values["image"]["repository"] == "ghcr.io/szymonrychu/any-sdd"


def test_database_from_cnpg_secret(values, layered_values):
    assert values["database"]["driver"] == "postgres"
    assert values["secretEnv"]["databaseUrl"] == {
        "secretName": "any-sdd-db-cluster-app",
        "key": "uri",
    }
    assert values["migrate"]["enabled"] is True
    db = layered_values("any-sdd-db")
    assert db["cluster"]["initdb"] == {"database": "anysdd", "owner": "anysdd"}
    assert db["backups"]["s3"]["path"] == "/any-sdd-db/"


def test_session_key_secret_name(values, repo_root):
    assert values["secretEnv"]["uiSessionKey"] == {
        "secretName": "any-sdd-ui",
        "key": "session-key",
    }
    raw = repo_root / "values/any-sdd/raw/ui-session.any-sdd.pre.secrets.yaml"
    assert raw.exists()
    assert "stringData" in yaml.safe_load(raw.read_text())


def test_oidc_without_tenants(values):
    config = values["config"]
    assert config["server"]["roles"] == ["api", "mcp", "ui"]
    assert config["server"]["public_url"] == "https://sdd.szymonrichert.pl"
    assert config["auth"]["oidc"] == {
        "issuer": "https://auth.szymonrichert.pl/realms/master",
        "audience": "any-sdd",
        "client_id": "any-sdd",
    }
    assert config["auth"]["claims"]["groups"] == "groups"
    assert "tenancy" not in config
    for role in ("readers", "writers", "approvers", "admins"):
        assert config["access"][role] == ["sdd-users"]
    assert values["ingress"]["enabled"] is False
