"""Envoy Gateway routes for lab.szymonrichert.pl (S-201 Task 8): parity with the live Ingresses.

One HTTPRoute per Ingress of namespace agents (13 on 2026-12-06, all on lab.szymonrichert.pl),
same path prefix and backend (the Service port `http`; since Task 21 the app port itself, with
no oauth2-proxy sidecar). The nginx denylist-source-range of the
node IPs becomes a SecurityPolicy deny rule, extended with the pod CIDR 10.245.0.0/16: behind
Envoy a pod reaches the route with its pod IP, not the node IP nginx sees today.
"""

import re
import shutil
import subprocess

import pytest
import yaml

pytestmark = pytest.mark.critical

HOST = "lab.szymonrichert.pl"
CHART = "oci://harbor.szymonrichert.pl/charts/gateway-routes"
DENYLIST = [
    "192.168.1.26/32",
    "192.168.1.27/32",
    "192.168.1.28/32",
    "192.168.1.29/32",
    "192.168.1.65/32",
    "10.245.0.0/16",
]
# Routes on their own host (app-level auth, no lab path): route: (host, backend, port, bodyLimit)
OWN_HOST = {"any-sdd": ("sdd.szymonrichert.pl", "any-sdd", 8080, "8Mi")}
# route (= live Ingress name): (path prefix, Service, port number of Service port `http`)
ROUTES = {
    "agents-app-connector-admin": ("/app/admin", "agents-app-connector-admin", 80),
    "agents-app-connector-device": ("/app/v1/sketch", "agents-app-connector-app", 80),
    "agents-history": ("/history", "agents-history", 80),
    "agents-matrix-connector-api": ("/matrix/api", "agents-matrix-connector-api", 8000),
    "agents-mindmap": ("/mindmap", "agents-mindmap-web", 80),
    "agents-orchestrator": ("/api", "agents-orchestrator", 80),
    "agents-schedule": ("/schedules", "agents-schedule-api", 80),
    "agents-taskboard": ("/taskboard", "agents-taskboard-web", 80),
    "agents-usage": ("/usage", "agents-usage", 80),
    "agents-vault": ("/vault", "agents-vault-web", 80),
    "agents-web": ("/", "agents-web", 8080),
    "agents-webhook-api": ("/webhooks/api", "agents-webhook-api", 80),
    "agents-webhook-ingest": ("/webhook", "agents-webhook-ingest", 80),
}
# Routes behind the shared login lab-sso (formerly the oauth2-proxy sidecar).
SSO = set(ROUTES) - {"agents-app-connector-device", "agents-webhook-ingest"}
ALL_ROUTES = set(ROUTES) | set(OWN_HOST)
# The former sidecar OAUTH2_PROXY_API_ROUTES ^/(api|...|app/admin)(/|$): 401, never a login redirect.
API_ROUTES = [
    "/api",
    "/history",
    "/schedules",
    "/taskboard",
    "/usage",
    "/vault",
    "/mindmap",
    "/matrix/api",
    "/webhooks/api",
    "/app/admin",
]
# Annotation parity beyond path and denylist: limit-rps, proxy-body-size, proxy-read/send-timeout.
EXTRAS = {
    "agents-app-connector-device": {"rateLimit": {"rps": 5}, "bodyLimit": "9Mi"},
    "agents-orchestrator": {"idleTimeout": "3600s"},
    "agents-taskboard": {"idleTimeout": "3600s"},
    "agents-webhook-ingest": {"bodyLimit": "6Mi"},
    "any-sdd": {"bodyLimit": "8Mi"},
}
RULE_TIMEOUTS = {"agents-webhook-ingest": "60s"}
# Rendered timeouts.request: 0s (disabled) on idleTimeout routes, whose SSE streams
# (orchestrator /api/v1/stream, taskboard /taskboard/api/v1/stream) are bounded only by
# streamIdleTimeout; else the chart default 60s.
STREAMING = {name for name, extra in EXTRAS.items() if "idleTimeout" in extra}
# gateway-routes >= 0.3.0 attaches by port 443, not sectionName https-<host>: the route
# survives edge-gateway replacing its per-host HTTPS listeners with one wildcard listener.
PARENT_REF = {
    "group": "gateway.networking.k8s.io",
    "kind": "Gateway",
    "name": "public",
    "namespace": "envoy-gateway-system",
    "port": 443,
}


@pytest.fixture(scope="module")
def routes(layered_values):
    return layered_values("gateway-routes")["routes"]


@pytest.fixture(scope="module")
def release(repo_root):
    doc = yaml.safe_load((repo_root / "helmfile.yaml.gotmpl").read_text())
    return next(r for r in doc["releases"] if r["name"] == "gateway-routes")


def test_release_declared(release, repo_root):
    assert release["chart"] == CHART
    assert release["namespace"] == "agents"
    assert release["condition"] == "gatewayRoutes.enabled"
    default = yaml.safe_load((repo_root / "environments" / "default.yaml").read_text())
    assert default["gatewayRoutes"]["enabled"] is True
    # local (k3s compose) has no Envoy Gateway CRDs.
    local = (repo_root / "environments" / "local.yaml.gotmpl").read_text()
    assert re.search(r"^gatewayRoutes:\s*\n\s+enabled:\s*false\b", local, re.MULTILINE)


def test_one_route_per_live_ingress(routes):
    assert set(routes) == ALL_ROUTES
    for name, (path, service, port) in ROUTES.items():
        route = routes[name]
        assert route["hostnames"] == [HOST], name
        assert len(route["rules"]) == 1, name
        rule = route["rules"][0]
        assert rule["matches"] == [{"path": {"type": "PathPrefix", "value": path}}], name
        assert rule["backend"] == {"service": service, "port": port}, name
        assert rule.get("timeout") == RULE_TIMEOUTS.get(name), name


def test_own_host_route(routes):
    for name, (host, service, port, _) in OWN_HOST.items():
        route = routes[name]
        assert route["hostnames"] == [host], name
        (rule,) = route["rules"]
        assert rule["matches"] == [{"path": {"type": "PathPrefix", "value": "/"}}], name
        assert rule["backend"] == {"service": service, "port": port}, name
        assert "sharedPolicy" not in route, name


def test_denylist(routes, layered_values):
    shared = layered_values("gateway-routes")["sharedPolicies"]["lab-sso"]
    assert shared["clientCIDRs"] == {"deny": DENYLIST}
    assert routes["agents-app-connector-device"]["clientCIDRs"] == {"deny": DENYLIST}
    assert "clientCIDRs" not in routes["agents-webhook-ingest"]


def test_sso_routes_share_lab_sso(routes):
    for name, route in routes.items():
        assert route.get("sharedPolicy") == ("lab-sso" if name in SSO else None), name
        if name in SSO:
            assert "clientCIDRs" not in route, name


def test_annotation_parity(routes):
    keys = {"rateLimit", "bodyLimit", "idleTimeout", "websocket", "oidc", "extAuth", "basicAuth"}
    for name, route in routes.items():
        got = {k: v for k, v in route.items() if k in keys}
        assert got == EXTRAS.get(name, {}), name
        assert route.get("securityHeaders", True) is True, name


@pytest.fixture(scope="module")
def rendered(release, layered_values, tmp_path_factory):
    if shutil.which("helm") is None:
        pytest.fail("helm is not on PATH (run under `mise exec`/`mise run`)")
    values = tmp_path_factory.mktemp("gateway-routes") / "values.yaml"
    values.write_text(yaml.safe_dump(layered_values("gateway-routes")))
    proc = subprocess.run(  # noqa: PLW1510
        ["helm", "template", "gateway-routes", CHART, "--version", release["version"]]
        + ["--namespace", "agents", "-f", str(values)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    docs = [d for d in yaml.safe_load_all(proc.stdout) if d]
    return {(d["kind"], d["metadata"]["name"]): d for d in docs}


def test_rendered_routes(rendered):
    httproutes = {n: d for (k, n), d in rendered.items() if k == "HTTPRoute"}
    assert set(httproutes) == ALL_ROUTES
    for name, (host, service, port, _) in OWN_HOST.items():
        assert httproutes[name]["spec"]["hostnames"] == [host], name
        (rule,) = httproutes[name]["spec"]["rules"]
        assert rule["backendRefs"] == [{"name": service, "port": port}], name
    for name, (path, service, port) in ROUTES.items():
        spec = httproutes[name]["spec"]
        assert spec["parentRefs"] == [PARENT_REF], name
        assert spec["hostnames"] == [HOST]
        (rule,) = spec["rules"]
        assert rule["matches"] == [{"path": {"type": "PathPrefix", "value": path}}]
        assert rule["backendRefs"] == [{"name": service, "port": port}]
        expected = "0s" if name in STREAMING else RULE_TIMEOUTS.get(name, "60s")
        assert rule["timeouts"] == {"request": expected}, name


def test_rendered_stream_idle_timeouts(rendered):
    for name in STREAMING:
        policy = rendered[("BackendTrafficPolicy", name)]
        assert policy["spec"]["timeout"] == {"http": {"streamIdleTimeout": "3600s"}}, name


def test_rendered_lab_sso(rendered):
    policies = {n: d for (k, n), d in rendered.items() if k == "SecurityPolicy"}
    assert set(policies) == {"lab-sso", "agents-app-connector-device"}
    spec = policies["lab-sso"]["spec"]
    assert sorted(t["name"] for t in spec["targetRefs"]) == sorted(SSO)
    oidc = spec["oidc"]
    assert oidc["clientID"] == "agents-orchestrator"
    assert oidc["clientSecret"] == {"name": "agents-orchestrator-oidc"}
    assert oidc["cookieDomain"] == HOST
    assert oidc["passThroughAuthHeader"] is True
    assert [h["value"] for h in oidc["denyRedirect"]["headers"]] == API_ROUTES
    authz = spec["authorization"]
    assert authz["defaultAction"] == "Deny"
    assert authz["rules"][0] == {
        "name": "deny-cidrs",
        "action": "Deny",
        "principal": {"clientCIDRs": DENYLIST},
    }
    (claim,) = authz["rules"][1]["principal"]["jwt"]["claims"]
    assert claim["values"] == ["agents-orchestrator"]
    device = policies["agents-app-connector-device"]["spec"]
    assert device["authorization"]["rules"] == [
        {"name": "deny-cidrs", "action": "Deny", "principal": {"clientCIDRs": DENYLIST}}
    ]
    assert set(device) == {"targetRefs", "authorization"}
