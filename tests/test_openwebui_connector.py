"""The S-214 Open WebUI connector wiring: releases, secrets, hosts and the openWebui.enabled gate."""

from pathlib import Path

import pytest
import yaml

RELAY_SECRET = "agents-openwebui-connector-relay-token"
CONNECTOR_RELEASES = {"agents-openwebui-connector", "agents-openwebui-connector-db"}


def _gotmpl(repo_root: Path, rel: str) -> str:
    return (repo_root / rel).read_text()


# Secret names are encrypted inside the raw SOPS files, so the expected name per file is listed here
# (tests/test_secrets.py checks the files hold exactly a Secret manifest).
RAW_SECRETS = {
    "values/agents-openwebui-connector/raw/orchestrator-token.agents-openwebui-connector.pre.secrets.yaml": "agents-openwebui-connector-orchestrator-token",
    "values/agents-openwebui-connector/raw/app.agents-openwebui-connector.pre.secrets.yaml": "agents-openwebui-connector-app",
    "values/agents-orchestrator/raw/relay-token.agents-orchestrator.pre.secrets.yaml": RELAY_SECRET,
}


def test_connector_values_reference_only_secrets_that_exist(repo_root, layered_values):
    values = layered_values("agents-openwebui-connector")
    for rel in RAW_SECRETS:
        assert (repo_root / rel).is_file(), rel
    for ref in (
        values["orchestrator"]["existingSecret"],
        values["relayExistingSecret"],
        values["app"]["existingSecret"],
    ):
        assert ref in RAW_SECRETS.values(), f"{ref} has no raw SOPS Secret in the repo"
    # The bot and admin keys come from Open WebUI itself: a manual Secret, never in git.
    assert values["webui"]["existingSecret"] == "agents-openwebui-connector-webui"
    assert values["webui"]["existingSecret"] not in RAW_SECRETS.values()


def test_relay_token_is_one_secret_for_both_sides(repo_root, layered_values):
    connector = layered_values("agents-openwebui-connector")
    orchestrator = yaml.safe_load(
        _gotmpl(repo_root, "values/agents-orchestrator/openwebui.yaml.gotmpl")
        .replace("{{- if .Values.openWebui.enabled }}", "")
        .replace("{{- end }}", "")
    )["openwebui"]
    assert connector["relayExistingSecret"] == orchestrator["existingSecret"] == RELAY_SECRET
    assert connector["relayExistingSecretKey"] == orchestrator["existingSecretKey"] == "token"
    assert orchestrator["url"] == "http://agents-openwebui-connector-service:8002"


def test_hosts_and_sso(layered_values):
    values = layered_values("agents-openwebui-connector")
    ingress = values["ingress"]
    assert [(h["host"], p["path"]) for h in ingress["hosts"] for p in h["paths"]] == [
        ("lab.szymonrichert.pl", "/openwebui")
    ]
    ann = values["podAnnotations"]
    assert ann["oauth2-proxy-admission/enable"] == "true"
    assert "openwebui" in ann["oauth2-proxy-admission/api-routes"]
    assert values["allowedCidrs"] == ["127.0.0.1/32"]
    art = values["artifactsIngress"]
    assert art["host"] == "artifacts.szymonrichert.pl"
    assert art["annotations"]["cert-manager.io/cluster-issuer"] == "letsencrypt-prod"
    assert not any("oauth2" in k for k in art["annotations"]), "artifacts host has no SSO"
    assert values["artifacts"]["baseUrl"] == "https://artifacts.szymonrichert.pl"
    assert "lab.szymonrichert.pl" in values["artifacts"]["sharedHosts"]


def test_app_url_origin_is_allowed_by_open_webui(layered_values):
    app_url = layered_values("agents-openwebui-connector")["app"]["url"]
    env = {e["name"]: e.get("value") for e in layered_values("open-webui")["extraEnvVars"]}
    assert env["APP_ALLOWED_PRIVATE_ORIGINS"] == app_url


def test_web_backend_is_appended_only_when_enabled(repo_root):
    text = _gotmpl(repo_root, "values/agents-web/openwebui.yaml.gotmpl")
    assert "if .Values.openWebui.enabled" in text
    assert '"basePath" "/openwebui/api"' in text and '"id" "openwebui"' in text


@pytest.mark.needs_sops_key
# The local environment stays free of both releases: tests/test_local_environment.py pins its exact set.
def test_gate_lives_on_the_releases(helmfile_build):
    rels = {r["name"]: r for d in helmfile_build() for r in d.get("releases", [])}
    for name in CONNECTOR_RELEASES:
        assert rels[name]["condition"] == "openWebui.enabled"
    assert "agents/open-webui" in rels["agents-openwebui-connector"]["needs"]
