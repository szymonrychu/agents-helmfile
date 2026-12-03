"""Deploy only semver-tagged images: every harbor containers image the helmfile deploys is X.Y.Z.

Harbor retention prunes sha7 tags within hours (incidents 2026-10-28 and 2026-10-31), so a sha7
pin stops pulling; the X.Y.Z tags a component's main build releases survive retention. A mapping
whose `repository` is a containers image must carry its `tag`: the charts default a missing tag to
their sha7 appVersion.
"""

import re

import pytest

pytestmark = pytest.mark.critical


PREFIX = "harbor.szymonrichert.pl/containers/"
IMAGE_REF = re.compile(r"harbor\.szymonrichert\.pl/containers/[^:\s]+:(\S+)")
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
COMPONENTS = (
    "agents-orchestrator",
    "agents-web",
    "agents-webhook",
    "agents-schedule",
    "agents-matrix-connector",
    "agents-usage",
    "agents-taskboard",
    "agents-history",
    "agents-app-connector",
    "agents-vault",
    "agents-mindmap",
    "agents-openwebui-connector",
)
# Every installed release of helmfile.yaml.gotmpl; test_every_installed_release_is_guarded keeps
# this list equal to what `helmfile build` renders.
RELEASES = (
    "agent-orchestrator-db",
    "agents-orchestrator-db",
    "agents-orchestrator",
    "agents-webhook-db",
    "agents-matrix-connector-db",
    "agents-schedule-db",
    "agents-usage-db",
    "agents-taskboard-db",
    "agents-app-connector-db",
    "agents-vault-db",
    "agents-mindmap-db",
    "agents-history-db",
    "agents-openwebui-db",
    "agents-openwebui-connector-db",
    "agents-webhook",
    "agents-schedule",
    "agents-usage",
    "agents-taskboard",
    "agents-app-connector",
    "agents-history",
    "agents-vault",
    "agents-mindmap",
    "agents-matrix-connector",
    "agents-web",
    "agents-embeddings",
    "open-webui",
    "agents-openwebui-connector",
)
# Releases whose image is not a harbor containers build and so is outside the X.Y.Z rule above:
# pinned instead by exact upstream tag plus sha256 digest (test_non_harbor_exceptions_pinned).
NON_HARBOR_EXCEPTIONS = {
    "agents-embeddings": "ghcr.io/huggingface/text-embeddings-inference",
}
NON_HARBOR_IMAGE = re.compile(r"^(?P<repo>[^:@\s]+):(?P<tag>[^@\s]+)@sha256:[0-9a-f]{64}$")


def _installed_releases(helmfile_build) -> list[str]:
    return [
        rel["name"]
        for doc in helmfile_build()
        for rel in doc.get("releases", [])
        if rel.get("installed", True) is not False
    ]


def _image_refs(node, path="") -> list[tuple[str, str | None]]:
    """Every containers image reference under `node` as (path, tag); tag None when missing."""
    refs: list[tuple[str, str | None]] = []
    if isinstance(node, dict):
        repo = node.get("repository")
        if isinstance(repo, str) and repo.startswith(PREFIX):
            tag = node.get("tag")
            refs.append((f"{path}.repository", None if tag is None else str(tag)))
        for key, val in node.items():
            refs.extend(_image_refs(val, f"{path}.{key}"))
    elif isinstance(node, list):
        for i, val in enumerate(node):
            refs.extend(_image_refs(val, f"{path}[{i}]"))
    elif isinstance(node, str):
        refs.extend((path, m.group(1)) for m in IMAGE_REF.finditer(node))
    return refs


@pytest.mark.needs_sops_key
def test_every_installed_release_is_guarded(helmfile_build):
    assert sorted(_installed_releases(helmfile_build)) == sorted(RELEASES)


@pytest.mark.parametrize("release", RELEASES)
def test_release_images_are_semver(release, layered_values):
    bad = [
        f"{path}: {tag!r}"
        for path, tag in _image_refs(layered_values(release))
        if tag is None or not SEMVER.match(tag)
    ]
    assert not bad, f"{release} deploys non-X.Y.Z containers tags: {bad}"


def test_every_component_has_a_containers_image(layered_values):
    for component in COMPONENTS:
        assert _image_refs(layered_values(component)), f"{component}: no containers image found"


@pytest.mark.parametrize(("release", "repo"), sorted(NON_HARBOR_EXCEPTIONS.items()))
def test_non_harbor_exceptions_pinned(release, repo, layered_values):
    match = NON_HARBOR_IMAGE.match(layered_values(release)["image"])
    assert match, f"{release}: image must be <repo>:<tag>@sha256:<digest>"
    assert match["repo"] == repo
    assert not _image_refs(layered_values(release)), "a harbor image would belong in COMPONENTS"


def test_open_webui_image_is_a_semver_tag(layered_values):
    """The upstream image comes through the Harbor ghcr proxy, so only the tag shape is guarded."""
    image = layered_values("open-webui")["image"]
    assert image["repository"] == "harbor.szymonrichert.pl/proxy-ghcr/open-webui/open-webui"
    assert SEMVER.match(str(image["tag"])), (
        f"open-webui image tag must be X.Y.Z, got {image['tag']!r}"
    )


def test_open_webui_connector_env_and_api_gate(layered_values):
    """The S-214 connector needs API keys, an allowed private origin, and a header-blind REST path."""
    values = layered_values("open-webui")
    env = {e["name"]: e.get("value") for e in values["extraEnvVars"]}
    assert env["ENABLE_API_KEYS"] == "true"
    assert (
        env["APP_ALLOWED_PRIVATE_ORIGINS"]
        == "http://agents-openwebui-connector-app.agents.svc.cluster.local:8004"
    )
    assert env["HOST"] == "127.0.0.1"
    conf = next(r for r in values["extraResources"] if r["kind"] == "ConfigMap")["data"][
        "default.conf"
    ]
    assert 'proxy_set_header X-Forwarded-Email ""' in conf
    assert 'proxy_set_header Cookie ""' in conf
    assert "Bearer sk-" in conf
    gate = next(c for c in values["extraInitContainers"] if c["name"] == "api-gate")
    assert gate["restartPolicy"] == "Always"
