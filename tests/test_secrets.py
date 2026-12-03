"""Encrypted secrets and the bootstrap script that creates them."""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.critical


ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "bootstrap-secrets.sh"
ADMIN_WH = "values/agents-webhook/raw/admin-tokens.agents-webhook.pre.secrets.yaml"
ADMIN_SCH = "values/agents-schedule/raw/admin-tokens.agents-schedule.pre.secrets.yaml"
SECRET_KEYS = {"apiVersion", "kind", "metadata.name", "type", "stringData.tokens"}
ORCH = "values/agents-orchestrator/default.secrets.yaml"
DB = "values/agents-orchestrator-db/default.secrets.yaml"
WH = "values/agents-webhook/default.secrets.yaml"
WH_TOKEN = "values/agents-orchestrator/service-token-agents-webhook.secrets.yaml"
SCH = "values/agents-schedule/default.secrets.yaml"
SCH_TOKEN = "values/agents-orchestrator/service-token-agents-schedule.secrets.yaml"
MX = "values/agents-matrix-connector/default.secrets.yaml"
MX_TOKEN = "values/agents-orchestrator/service-token-agents-matrix-connector.secrets.yaml"
CHAT = "values/agents-orchestrator/chat-token.secrets.yaml"
CHAT_HASH = "values/agents-matrix-connector/agent-token.secrets.yaml"
USG = "values/agents-usage/default.secrets.yaml"
USG_HASH = "values/agents-orchestrator/service-token-agents-usage.secrets.yaml"
USG_TOKENS = "values/agents-usage/raw/service-tokens.agents-usage.pre.secrets.yaml"
USG_ORCH = "values/agents-orchestrator/usage-token.secrets.yaml"
USG_INGEST = "values/agents-usage/raw/ingest-token.agents-usage.pre.secrets.yaml"
# Every file the usage bootstraps write; the sandboxes of the other tests pre-create them all.
USAGE_FILES = (USG, USG_HASH, USG_TOKENS, USG_ORCH, USG_INGEST)
TB = "values/agents-taskboard/default.secrets.yaml"
TB_HASH = "values/agents-orchestrator/service-token-agents-taskboard.secrets.yaml"
TB_RELAY = "values/agents-taskboard/relay-token.secrets.yaml"
TB_ORCH = "values/agents-orchestrator/taskboard-token.secrets.yaml"
TB_DB = "values/agents-taskboard-db/default.secrets.yaml"
# Every file the taskboard bootstraps write; the sandboxes of the other tests pre-create them all.
TASKBOARD_FILES = (TB, TB_HASH, TB_RELAY, TB_ORCH)
# S-51: the taskboard's usage token (usage.token); its bootstrap also re-encrypts USG_TOKENS.
TB_USAGE = "values/agents-taskboard/usage-token.secrets.yaml"
TB_USAGE_FILES = (TB_USAGE,)
# Placeholder line standing in for the orchestrator's token already in the raw tokens Secret.
EXISTING_USAGE_LINE = "EXISTING-ORCHESTRATOR-LINE"
HIS_TOKENS = "values/agents-history/raw/service-tokens.agents-history.pre.secrets.yaml"
HIS_ORCH = "values/agents-orchestrator/history-token.secrets.yaml"
HIS_INGEST = "values/agents-history/raw/ingest-token.agents-history.pre.secrets.yaml"
HIS_DB = "values/agents-history-db/default.secrets.yaml"
# Every file the history bootstraps write; the sandboxes of the other tests pre-create them all.
HISTORY_FILES = (HIS_TOKENS, HIS_ORCH, HIS_INGEST)
APP = "values/agents-app-connector/default.secrets.yaml"
APP_HASH = "values/agents-orchestrator/service-token-agents-app-connector.secrets.yaml"
APP_DB = "values/agents-app-connector-db/default.secrets.yaml"
# Every file the app-connector bootstrap writes; the sandboxes of the other tests pre-create them all.
APP_FILES = (APP, APP_HASH)
TB_DELEGATE = "values/agents-taskboard/delegate-token.secrets.yaml"
APP_TB = "values/agents-app-connector/taskboard-token.secrets.yaml"
MX_TB = "values/agents-matrix-connector/taskboard-token.secrets.yaml"
VLT = "values/agents-vault/default.secrets.yaml"
VLT_HASH = "values/agents-orchestrator/service-token-agents-vault.secrets.yaml"
VLT_TOKENS = "values/agents-vault/raw/service-tokens.agents-vault.pre.secrets.yaml"
VLT_ORCH = "values/agents-orchestrator/vault-token.secrets.yaml"
VLT_DB = "values/agents-vault-db/default.secrets.yaml"
# Every file the vault bootstraps write; the sandboxes of the other tests pre-create them all.
VAULT_FILES = (VLT, VLT_HASH, VLT_TOKENS, VLT_ORCH)
MM_ORCH = "values/agents-mindmap/raw/orchestrator-token.agents-mindmap.pre.secrets.yaml"
MM_RELAY = "values/agents-mindmap/raw/relay-token.agents-mindmap.pre.secrets.yaml"
MM_TB = "values/agents-mindmap/raw/taskboard-token.agents-mindmap.pre.secrets.yaml"
MM_HASH = "values/agents-orchestrator/service-token-agents-mindmap.secrets.yaml"
MM_RELAY_ORCH = "values/agents-orchestrator/mindmap-token.secrets.yaml"
MM_TB_FILE = "values/agents-taskboard/mindmap-token.secrets.yaml"
MM_DB = "values/agents-mindmap-db/default.secrets.yaml"
# Every file the mindmap bootstrap writes; the sandboxes of the other tests pre-create them all.
MINDMAP_FILES = (MM_ORCH, MM_RELAY, MM_TB, MM_HASH, MM_RELAY_ORCH, MM_TB_FILE)
OW_ORCH = "values/agents-openwebui-connector/raw/orchestrator-token.agents-openwebui-connector.pre.secrets.yaml"
OW_APP = "values/agents-openwebui-connector/raw/app.agents-openwebui-connector.pre.secrets.yaml"
OW_RELAY = "values/agents-orchestrator/raw/relay-token.agents-orchestrator.pre.secrets.yaml"
OW_HASH = "values/agents-orchestrator/service-token-agents-openwebui-connector.secrets.yaml"
OW_DB = "values/agents-openwebui-connector-db/default.secrets.yaml"
# Every file the Open WebUI connector bootstrap writes; the sandboxes of the other tests pre-create them all.
OWUI_FILES = (OW_ORCH, OW_APP, OW_RELAY, OW_HASH)
SECRET_VARS = ("token", "master", "access", "secret", "plain", "value")


def _leaves(node, prefix=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, f"{prefix}{k}.")
    elif node is not None:
        yield prefix.rstrip("."), node


def _load(rel: str) -> dict:
    return yaml.safe_load((ROOT / rel).read_text())


@pytest.mark.parametrize(
    ("rel", "keys"),
    [
        (ORCH, {"claude.token", "masterKey.value", "admin.webhook.token", "admin.schedule.token"}),
        (DB, {"backups.s3.accessKey", "backups.s3.secretKey"}),
        (WH, {"orchestrator.token", "endpointKey"}),
        (WH_TOKEN, {"serviceApi.tokenHashes.agents-webhook"}),
        (SCH, {"orchestrator.token"}),
        (SCH_TOKEN, {"serviceApi.tokenHashes.agents-schedule"}),
        (CHAT, {"chat.token"}),
        (CHAT_HASH, {"agentApi.tokenSha256"}),
        (TB, {"orchestrator.token"}),
        (TB_HASH, {"serviceApi.tokenHashes.agents-taskboard"}),
        (TB_RELAY, {"relayToken"}),
        (TB_ORCH, {"taskboard.token"}),
        (TB_USAGE, {"usage.token"}),
        (TB_DB, {"backups.s3.accessKey", "backups.s3.secretKey"}),
        (APP, {"orchestrator.token"}),
        (APP_HASH, {"serviceApi.tokenHashes.agents-app-connector"}),
        (APP_DB, {"backups.s3.accessKey", "backups.s3.secretKey"}),
        (HIS_DB, {"backups.s3.accessKey", "backups.s3.secretKey"}),
        (HIS_ORCH, {"admin.history.token"}),
        (HIS_TOKENS, SECRET_KEYS),
        (VLT, {"orchestrator.token"}),
        (VLT_HASH, {"serviceApi.tokenHashes.agents-vault"}),
        (VLT_ORCH, {"vault.token"}),
        (VLT_TOKENS, SECRET_KEYS),
        (MM_ORCH, (SECRET_KEYS - {"stringData.tokens"}) | {"stringData.token"}),
        (MM_RELAY, (SECRET_KEYS - {"stringData.tokens"}) | {"stringData.token"}),
        (MM_TB, (SECRET_KEYS - {"stringData.tokens"}) | {"stringData.token"}),
        (MM_HASH, {"serviceApi.tokenHashes.agents-mindmap"}),
        (MM_RELAY_ORCH, {"mindmap.token"}),
        (MM_TB_FILE, {"mindmapTokens"}),
        (MM_DB, {"backups.s3.accessKey", "backups.s3.secretKey"}),
        (OW_DB, {"backups.s3.accessKey", "backups.s3.secretKey"}),
        (OW_ORCH, (SECRET_KEYS - {"stringData.tokens"}) | {"stringData.token"}),
        (OW_RELAY, (SECRET_KEYS - {"stringData.tokens"}) | {"stringData.token"}),
        (
            OW_APP,
            (SECRET_KEYS - {"stringData.tokens"})
            | {"stringData.api-key", "stringData.signing-key"},
        ),
        (OW_HASH, {"serviceApi.tokenHashes.agents-openwebui-connector"}),
        (VLT_DB, {"backups.s3.accessKey", "backups.s3.secretKey"}),
        (HIS_INGEST, (SECRET_KEYS - {"stringData.tokens"}) | {"stringData.token"}),
        (ADMIN_WH, SECRET_KEYS),
        (ADMIN_SCH, SECRET_KEYS),
    ],
)
def test_secrets_files_encrypted_with_expected_keys(rel, keys):
    doc = _load(rel)
    assert doc["sops"]["pgp"], "no pgp recipient"
    data = {k: v for k, v in doc.items() if k != "sops"}
    found = dict(_leaves(data))
    assert set(found) == keys
    for path, leaf in found.items():
        assert str(leaf).startswith("ENC["), f"{rel}:{path} is not encrypted"


def test_script_never_prints_values():
    src = SCRIPT.read_text()
    assert not re.search(r"^\s*set\s+-\w*x", src, re.MULTILINE), "xtrace enabled"
    assert "set -euo pipefail" in src
    assert "bash -x" not in src
    for line in src.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if re.search(r"\b(echo|printf)\b", stripped):
            assert not re.search(r"\$\{?(\w+)", stripped) or not any(
                v in m.lower() for m in re.findall(r"\$\{?(\w+)", stripped) for v in SECRET_VARS
            ), f"prints a secret-bearing variable: {stripped}"
    r = subprocess.run(
        ["shellcheck", "--severity=error", str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, r.stdout


def _sandbox(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "bootstrap-secrets.sh")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("kubectl", "sops", "yq", "jq", "openssl"):
        stub = bindir / tool
        stub.write_text(f"#!/bin/sh\necho called {tool} >> '{tmp_path}/calls'\nexit 99\n")
        stub.chmod(0o755)
    return bindir


def _run(tmp_path: Path, bindir: Path, *bash_args: str) -> subprocess.CompletedProcess:
    # BASH_ENV would re-prepend the real tool dirs and let the script reach the real cluster.
    env = {k: v for k, v in os.environ.items() if k not in ("BASH_ENV", "ENV")}
    env["PATH"] = f"{bindir}:/usr/bin:/bin"
    return subprocess.run(
        ["bash", *bash_args, str(tmp_path / "scripts" / "bootstrap-secrets.sh")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_script_does_not_overwrite_existing(tmp_path):
    bindir = _sandbox(tmp_path)
    for rel in (
        ORCH,
        DB,
        WH,
        WH_TOKEN,
        SCH,
        SCH_TOKEN,
        MX,
        MX_TOKEN,
        CHAT,
        CHAT_HASH,
        *USAGE_FILES,
        *TASKBOARD_FILES,
        *TB_USAGE_FILES,
        *HISTORY_FILES,
        *APP_FILES,
        *VAULT_FILES,
        *MINDMAP_FILES,
        *OWUI_FILES,
    ):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    for rel in (
        ORCH,
        DB,
        WH,
        WH_TOKEN,
        SCH,
        SCH_TOKEN,
        MX,
        MX_TOKEN,
        CHAT,
        CHAT_HASH,
        *USAGE_FILES,
        *TASKBOARD_FILES,
        *TB_USAGE_FILES,
        *HISTORY_FILES,
        *APP_FILES,
        *VAULT_FILES,
        *MINDMAP_FILES,
        *OWUI_FILES,
    ):
        assert (tmp_path / rel).read_text() == "sentinel: keep\n"
    assert not (tmp_path / "calls").exists(), "touched kubectl/sops/openssl despite existing files"


def test_script_exits_1_naming_namespaces_when_token_missing(tmp_path):
    bindir = _sandbox(tmp_path)
    (bindir / "kubectl").write_text("#!/bin/sh\necho '{\"items\":[]}'\n")
    (bindir / "jq").unlink()
    real_jq = shutil.which("jq")
    if shutil.which("mise"):
        out = subprocess.run(["mise", "which", "jq"], capture_output=True, text=True, check=False)
        real_jq = out.stdout.strip() or real_jq
    (bindir / "jq").symlink_to(real_jq)
    r = _run(tmp_path, bindir)
    assert r.returncode == 1
    assert "tatara" in r.stderr and "magic-trainer" in r.stderr
    assert not (tmp_path / ORCH).exists()


def _decrypt(rel: str) -> dict:
    # In-process only: the plaintext is parsed and compared, never printed or written.
    r = subprocess.run(
        ["sops", "--decrypt", str(ROOT / rel)], capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, "sops could not decrypt (key unavailable?)"
    return yaml.safe_load(r.stdout)


@pytest.mark.needs_sops_key
def test_webhook_token_hash_matches():
    token = _decrypt(WH)["orchestrator"]["token"]
    digest = _decrypt(WH_TOKEN)["serviceApi"]["tokenHashes"]["agents-webhook"]
    assert digest == hashlib.sha256(token.encode()).hexdigest()


def test_webhook_secrets_never_rotate(tmp_path):
    bindir = _sandbox(tmp_path)
    for rel in (
        ORCH,
        DB,
        SCH,
        SCH_TOKEN,
        MX,
        MX_TOKEN,
        CHAT,
        CHAT_HASH,
        *USAGE_FILES,
        *TASKBOARD_FILES,
        *TB_USAGE_FILES,
        *HISTORY_FILES,
        *APP_FILES,
        *VAULT_FILES,
        *MINDMAP_FILES,
        *OWUI_FILES,
    ):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    # both present: nothing happens
    for rel in (WH, WH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "calls").exists()
    for rel in (WH, WH_TOKEN):
        assert (tmp_path / rel).read_text() == "sentinel: keep\n"
    # exactly one present: exit 1 naming both, nothing written, nothing called
    for present, absent in ((WH, WH_TOKEN), (WH_TOKEN, WH)):
        (tmp_path / absent).unlink()
        r = _run(tmp_path, bindir)
        assert r.returncode == 1
        assert WH in r.stderr and WH_TOKEN in r.stderr
        assert not (tmp_path / absent).exists()
        assert (tmp_path / present).read_text() == "sentinel: keep\n"
        assert not (tmp_path / "calls").exists()
        (tmp_path / absent).write_text("sentinel: keep\n")


def test_webhook_bootstrap_writes_no_sources(tmp_path):
    bindir = _sandbox(tmp_path)
    for tool in ("jq", "openssl"):
        (bindir / tool).unlink()
        real = shutil.which(tool)
        if tool == "jq" and shutil.which("mise"):
            out = subprocess.run(
                ["mise", "which", "jq"], capture_output=True, text=True, check=False
            )
            real = out.stdout.strip() or real
        (bindir / tool).symlink_to(real)
    # Fake sops: records the plaintext it is asked to encrypt (stays in the sandbox) and emits a stub.
    (bindir / "sops").write_text(
        '#!/bin/sh\ncat > "$(mktemp "' + str(tmp_path) + "/plain.XXXXXX\")\"\necho 'sops: stub'\n"
    )
    for rel in (
        ORCH,
        DB,
        SCH,
        SCH_TOKEN,
        MX,
        MX_TOKEN,
        CHAT,
        CHAT_HASH,
        *USAGE_FILES,
        *TASKBOARD_FILES,
        *TB_USAGE_FILES,
        *HISTORY_FILES,
        *APP_FILES,
        *VAULT_FILES,
        *MINDMAP_FILES,
        *OWUI_FILES,
    ):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    docs = [json.loads(f.read_text()) for f in tmp_path.glob("plain.*")]
    assert len(docs) == 2
    wh = next(d for d in docs if "orchestrator" in d)
    assert set(wh) == {"orchestrator", "endpointKey"}
    assert set(wh["orchestrator"]) == {"token"}
    assert len(base64.b64decode(wh["endpointKey"], validate=True)) == 32
    assert "sources" not in wh
    assert wh["endpointKey"] not in r.stdout + r.stderr


@pytest.mark.needs_sops_key
def test_webhook_secrets_have_no_sources():
    doc = _decrypt(WH)
    assert set(doc) == {"orchestrator", "endpointKey"}
    assert len(base64.b64decode(doc["endpointKey"], validate=True)) == 32
    assert doc["orchestrator"]["token"]
    digest = _decrypt(WH_TOKEN)["serviceApi"]["tokenHashes"]["agents-webhook"]
    assert digest == hashlib.sha256(doc["orchestrator"]["token"].encode()).hexdigest()


def _schedule_sandbox(tmp_path: Path) -> Path:
    """Sandbox with real jq/openssl and a fake sops that keeps each plaintext by target name."""
    bindir = _sandbox(tmp_path)
    for tool in ("jq", "openssl"):
        (bindir / tool).unlink()
        real = shutil.which(tool)
        if tool == "jq" and shutil.which("mise"):
            out = subprocess.run(
                ["mise", "which", "jq"], capture_output=True, text=True, check=False
            )
            real = out.stdout.strip() or real
        (bindir / tool).symlink_to(real)
    plain = tmp_path / "plain"
    plain.mkdir()
    (bindir / "sops").write_text(
        "#!/bin/sh\n"
        # decrypt: the plaintext last encrypted for the file, else a one-line tokens manifest
        'if [ "$1" = "--decrypt" ]; then\n'
        "  for last; do :; done\n"
        '  name="$(echo "$last" | tr / _)"\n'
        f'  if [ -f "{plain}/$name" ]; then cat "{plain}/$name"; exit 0; fi\n'
        '  echo \'{"apiVersion":"v1","kind":"Secret","metadata":'
        f'{{"name":"agents-usage-service-tokens"}},"type":"Opaque","stringData":{{"tokens":"{EXISTING_USAGE_LINE}"}}}}\'\n'
        "  exit 0\n"
        "fi\n"
        'while [ "$1" != "--filename-override" ]; do shift; done\n'
        'name="$(echo "$2" | tr / _)"\n'
        f'cat > "{plain}/$name"\n'
        "echo 'sops: stub'\n"
    )
    for rel in (
        ORCH,
        DB,
        WH,
        WH_TOKEN,
        MX,
        MX_TOKEN,
        CHAT,
        CHAT_HASH,
        *USAGE_FILES,
        *TASKBOARD_FILES,
        *TB_USAGE_FILES,
        *HISTORY_FILES,
        *APP_FILES,
        *VAULT_FILES,
        *MINDMAP_FILES,
        *OWUI_FILES,
    ):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    return bindir


def _plain(tmp_path: Path, rel: str) -> dict:
    return json.loads((tmp_path / "plain" / rel.replace("/", "_")).read_text())


def test_schedule_service_token_bootstrapped(tmp_path):
    bindir = _schedule_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / SCH).read_text() == "sops: stub\n"
    assert (tmp_path / SCH_TOKEN).read_text() == "sops: stub\n"
    sch = _plain(tmp_path, SCH)
    assert set(sch) == {"orchestrator"}
    assert set(sch["orchestrator"]) == {"token"}
    token = sch["orchestrator"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", token)
    hashes = _plain(tmp_path, SCH_TOKEN)
    assert set(hashes) == {"serviceApi"}
    assert hashes["serviceApi"] == {
        "tokenHashes": {"agents-schedule": hashlib.sha256(token.encode()).hexdigest()}
    }


def test_schedule_service_token_idempotent(tmp_path):
    bindir = _schedule_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    first = {rel: _plain(tmp_path, rel) for rel in (SCH, SCH_TOKEN)}
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert {rel: _plain(tmp_path, rel) for rel in (SCH, SCH_TOKEN)} == first
    # exactly one present: exit 1 naming both, the survivor untouched, nothing written
    for present, absent in ((SCH, SCH_TOKEN), (SCH_TOKEN, SCH)):
        (tmp_path / absent).unlink()
        (tmp_path / present).write_text("sentinel: keep\n")
        r = _run(tmp_path, bindir)
        assert r.returncode == 1
        assert SCH in r.stderr and SCH_TOKEN in r.stderr
        assert not (tmp_path / absent).exists()
        assert (tmp_path / present).read_text() == "sentinel: keep\n"
        (tmp_path / absent).write_text("sentinel: keep\n")


def test_schedule_service_token_not_printed(tmp_path):
    bindir = _schedule_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    token = _plain(tmp_path, SCH)["orchestrator"]["token"]
    digest = hashlib.sha256(token.encode()).hexdigest()
    for stream in (r.stdout, r.stderr):
        assert token not in stream
        assert digest not in stream


def test_matrix_connector_secrets_encrypted_with_expected_keys():
    for rel, keys in (
        (MX, {"orchestrator.token", "matrix.accessToken"}),
        (MX_TOKEN, {"serviceApi.tokenHashes.agents-matrix-connector"}),
    ):
        doc = _load(rel)
        assert doc["sops"]["pgp"], "no pgp recipient"
        found = dict(_leaves({k: v for k, v in doc.items() if k != "sops"}))
        assert set(found) == keys
        for path, leaf in found.items():
            assert str(leaf).startswith("ENC["), f"{rel}:{path} is not encrypted"


@pytest.mark.needs_sops_key
def test_matrix_connector_token_hash_matches():
    token = _decrypt(MX)["orchestrator"]["token"]
    digest = _decrypt(MX_TOKEN)["serviceApi"]["tokenHashes"]["agents-matrix-connector"]
    assert digest == hashlib.sha256(token.encode()).hexdigest()


MATRIX_TOKEN = "syt_matrix_access_token_value"


def _matrix_sandbox(tmp_path: Path) -> Path:
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in (MX, MX_TOKEN):
        (tmp_path / rel).unlink(missing_ok=True)
    return bindir


def _run_matrix(tmp_path: Path, bindir: Path, token_file: Path | None):
    env = {k: v for k, v in os.environ.items() if k not in ("BASH_ENV", "ENV")}
    env["PATH"] = f"{bindir}:/usr/bin:/bin"
    env.pop("MATRIX_CONNECTOR_TOKEN_FILE", None)
    if token_file is not None:
        env["MATRIX_CONNECTOR_TOKEN_FILE"] = str(token_file)
    return subprocess.run(
        ["bash", str(tmp_path / "scripts" / "bootstrap-secrets.sh")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_matrix_connector_secrets_never_rotate(tmp_path):
    bindir = _matrix_sandbox(tmp_path)
    tf = tmp_path / "token"
    tf.write_text(MATRIX_TOKEN + "\n")
    r = _run_matrix(tmp_path, bindir, tf)
    assert r.returncode == 0, r.stderr
    mx = _plain(tmp_path, MX)
    assert set(mx) == {"orchestrator", "matrix"}
    assert mx["matrix"] == {"accessToken": MATRIX_TOKEN}
    svc = mx["orchestrator"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", svc)
    assert _plain(tmp_path, MX_TOKEN) == {
        "serviceApi": {
            "tokenHashes": {"agents-matrix-connector": hashlib.sha256(svc.encode()).hexdigest()}
        }
    }
    # both present: nothing rotates, token file no longer needed
    first = {rel: _plain(tmp_path, rel) for rel in (MX, MX_TOKEN)}
    r = _run_matrix(tmp_path, bindir, None)
    assert r.returncode == 0, r.stderr
    assert {rel: _plain(tmp_path, rel) for rel in (MX, MX_TOKEN)} == first
    # exactly one present: exit 1 naming both, survivor untouched
    for present, absent in ((MX, MX_TOKEN), (MX_TOKEN, MX)):
        (tmp_path / absent).unlink()
        (tmp_path / present).write_text("sentinel: keep\n")
        r = _run_matrix(tmp_path, bindir, tf)
        assert r.returncode == 1
        assert MX in r.stderr and MX_TOKEN in r.stderr
        assert not (tmp_path / absent).exists()
        assert (tmp_path / present).read_text() == "sentinel: keep\n"
        (tmp_path / absent).write_text("sentinel: keep\n")
    # missing or empty token file: exit 1 naming the variable, nothing written
    for rel in (MX, MX_TOKEN):
        (tmp_path / rel).unlink()
    empty = tmp_path / "empty"
    empty.write_text("")
    for tfile in (None, tmp_path / "absent", empty):
        r = _run_matrix(tmp_path, bindir, tfile)
        assert r.returncode == 1
        assert "MATRIX_CONNECTOR_TOKEN_FILE" in r.stderr
        assert not (tmp_path / MX).exists() and not (tmp_path / MX_TOKEN).exists()


def test_matrix_connector_never_prints_values(tmp_path):
    bindir = _matrix_sandbox(tmp_path)
    tf = tmp_path / "token"
    tf.write_text(MATRIX_TOKEN)
    r = _run_matrix(tmp_path, bindir, tf)
    assert r.returncode == 0, r.stderr
    svc = _plain(tmp_path, MX)["orchestrator"]["token"]
    digest = hashlib.sha256(svc.encode()).hexdigest()
    for stream in (r.stdout, r.stderr):
        for value in (MATRIX_TOKEN, svc, digest):
            assert value not in stream


def _chat_sandbox(tmp_path: Path) -> Path:
    """Every target present except the two chat token files."""
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in (CHAT, CHAT_HASH):
        (tmp_path / rel).unlink()
    return bindir


def _encrypted(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in (tmp_path / "plain").iterdir())


def test_chat_token_bootstrapped(tmp_path):
    bindir = _chat_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in (CHAT, CHAT_HASH))
    for rel in (CHAT, CHAT_HASH):
        assert (tmp_path / rel).read_text() == "sops: stub\n"
    chat = _plain(tmp_path, CHAT)
    assert set(chat) == {"chat"}
    assert set(chat["chat"]) == {"token"}
    token = chat["chat"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", token)
    assert _plain(tmp_path, CHAT_HASH) == {
        "agentApi": {"tokenSha256": hashlib.sha256(token.encode()).hexdigest()}
    }


def test_chat_token_never_rotates(tmp_path):
    bindir = _chat_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    # both present: nothing is encrypted again, both files untouched
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    for rel in (CHAT, CHAT_HASH):
        assert (tmp_path / rel).read_text() == "sops: stub\n"
    # exactly one present: exit 1 naming both, the survivor untouched, nothing written
    for present, absent in ((CHAT, CHAT_HASH), (CHAT_HASH, CHAT)):
        (tmp_path / absent).unlink()
        (tmp_path / present).write_text("sentinel: keep\n")
        r = _run(tmp_path, bindir)
        assert r.returncode == 1
        assert CHAT in r.stderr and CHAT_HASH in r.stderr
        assert not (tmp_path / absent).exists()
        assert (tmp_path / present).read_text() == "sentinel: keep\n"
        assert _encrypted(tmp_path) == []
        (tmp_path / absent).write_text("sentinel: keep\n")


def test_chat_token_not_printed(tmp_path):
    # Plain and traced (bash -x) runs, each in its own sandbox so each mints a token.
    for name, bash_args in (("plain-run", ()), ("traced-run", ("-x",))):
        root = tmp_path / name
        root.mkdir()
        bindir = _chat_sandbox(root)
        r = _run(root, bindir, *bash_args)
        assert r.returncode == 0, r.stderr
        token = _plain(root, CHAT)["chat"]["token"]
        digest = _plain(root, CHAT_HASH)["agentApi"]["tokenSha256"]
        for stream in (r.stdout, r.stderr):
            assert token not in stream, f"{name}: token printed"
            assert digest not in stream, f"{name}: hash printed"


def _usage_sandbox(tmp_path: Path) -> Path:
    """Every target present except the five usage files."""
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in USAGE_FILES:
        (tmp_path / rel).unlink()
    return bindir


def _manifest(name: str, key: str, value: str) -> dict:
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": name},
        "type": "Opaque",
        "stringData": {key: value},
    }


def test_usage_secrets_bootstrapped(tmp_path):
    bindir = _usage_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in USAGE_FILES)
    for rel in USAGE_FILES:
        assert (tmp_path / rel).read_text() == "sops: stub\n"
    # orchestrator to usage: the raw tokens Secret and the orchestrator's copy, the same token
    orch = _plain(tmp_path, USG_ORCH)
    assert set(orch) == {"usage"}
    assert set(orch["usage"]) == {"token"}
    token = orch["usage"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", token)
    assert _plain(tmp_path, USG_TOKENS) == _manifest("agents-usage-service-tokens", "tokens", token)
    # usage to orchestrator: the watcher's token and the orchestrator's hash of it
    usg = _plain(tmp_path, USG)
    assert set(usg) == {"orchestrator"}
    assert set(usg["orchestrator"]) == {"token"}
    watcher = usg["orchestrator"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", watcher)
    assert watcher != token
    assert _plain(tmp_path, USG_HASH) == {
        "serviceApi": {
            "tokenHashes": {"agents-usage": hashlib.sha256(watcher.encode()).hexdigest()}
        }
    }
    # the agents' ingest token: one raw Secret, no newline, long enough, its own value
    ingest = _plain(tmp_path, USG_INGEST)
    value = ingest["stringData"]["token"]
    assert ingest == _manifest("agents-usage-ingest", "token", value)
    assert len(value) >= 32
    assert value == value.strip() and "\n" not in value
    assert value not in (token, watcher)


def test_usage_token_pair_never_rotates(tmp_path):
    bindir = _usage_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    # all present: nothing is encrypted again
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    # exactly one of a pair present: exit 1 naming both, the survivor untouched, nothing written
    for pair in ((USG_TOKENS, USG_ORCH), (USG, USG_HASH)):
        for present, absent in (pair, pair[::-1]):
            (tmp_path / absent).unlink()
            (tmp_path / present).write_text("sentinel: keep\n")
            r = _run(tmp_path, bindir)
            assert r.returncode == 1
            assert pair[0] in r.stderr and pair[1] in r.stderr
            assert not (tmp_path / absent).exists()
            assert (tmp_path / present).read_text() == "sentinel: keep\n"
            assert _encrypted(tmp_path) == []
            (tmp_path / absent).write_text("sentinel: keep\n")


def test_usage_ingest_token_never_rotates(tmp_path):
    bindir = _usage_sandbox(tmp_path)
    for rel in USAGE_FILES:
        if rel != USG_INGEST:
            (tmp_path / rel).write_text("sentinel: keep\n")
    assert _run(tmp_path, bindir).returncode == 0
    assert _encrypted(tmp_path) == [USG_INGEST.replace("/", "_")]
    (tmp_path / "plain" / USG_INGEST.replace("/", "_")).unlink()
    (tmp_path / USG_INGEST).write_text("sentinel: keep\n")
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    assert (tmp_path / USG_INGEST).read_text() == "sentinel: keep\n"


def test_usage_tokens_not_printed(tmp_path):
    for name, bash_args in (("plain-run", ()), ("traced-run", ("-x",))):
        root = tmp_path / name
        root.mkdir()
        bindir = _usage_sandbox(root)
        r = _run(root, bindir, *bash_args)
        assert r.returncode == 0, r.stderr
        secrets = [
            _plain(root, USG_ORCH)["usage"]["token"],
            _plain(root, USG)["orchestrator"]["token"],
            _plain(root, USG_INGEST)["stringData"]["token"],
        ]
        secrets.append(hashlib.sha256(secrets[1].encode()).hexdigest())
        for stream in (r.stdout, r.stderr):
            for value in secrets:
                assert value not in stream, f"{name}: a usage secret was printed"


def _secrets_of(docs: list[dict], release: str) -> list[str]:
    for doc in docs:
        for rel in doc.get("releases", []):
            if rel["name"] == release:
                return [s if isinstance(s, str) else s.get("path", "") for s in rel["secrets"]]
    raise AssertionError(f"release {release} not rendered")


@pytest.mark.needs_sops_key
def test_chat_token_files_listed_on_releases(helmfile_build):
    docs = helmfile_build()
    orch = _secrets_of(docs, "agents-orchestrator")
    assert CHAT in orch and orch.index(CHAT) > orch.index(ORCH)
    assert CHAT_HASH not in orch
    assert _secrets_of(docs, "agents-matrix-connector") == [MX, CHAT_HASH, MX_TB]
    assert _secrets_of(docs, "agents-app-connector") == [APP, APP_TB]


@pytest.mark.needs_sops_key
def test_chat_token_hash_matches():
    token = _decrypt(CHAT)["chat"]["token"]
    assert _decrypt(CHAT_HASH) == {
        "agentApi": {"tokenSha256": hashlib.sha256(token.encode()).hexdigest()}
    }


def _taskboard_sandbox(tmp_path: Path) -> Path:
    """Every target present except the four taskboard files."""
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in TASKBOARD_FILES:
        (tmp_path / rel).unlink()
    return bindir


def _app_sandbox(tmp_path: Path) -> Path:
    """Every target present except the two app-connector files."""
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in APP_FILES:
        (tmp_path / rel).unlink()
    return bindir


def _vault_sandbox(tmp_path: Path) -> Path:
    """Every target present except the four vault files."""
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in VAULT_FILES:
        (tmp_path / rel).unlink()
    return bindir


def _mindmap_sandbox(tmp_path: Path) -> Path:
    """Every target present except the six mindmap files."""
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in MINDMAP_FILES:
        (tmp_path / rel).unlink()
    return bindir


def _owui_sandbox(tmp_path: Path) -> Path:
    """Every target present except the four Open WebUI connector files."""
    bindir = _mindmap_sandbox(tmp_path)
    for rel in MINDMAP_FILES:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in OWUI_FILES:
        (tmp_path / rel).unlink()
    return bindir


def _history_sandbox(tmp_path: Path) -> Path:
    """Every target present except the three history files."""
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in HISTORY_FILES:
        (tmp_path / rel).unlink()
    return bindir


def test_taskboard_secrets_bootstrapped(tmp_path):
    bindir = _taskboard_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in TASKBOARD_FILES)
    # taskboard to orchestrator: the notifier's service token and the orchestrator's hash of it
    tb = _plain(tmp_path, TB)
    assert set(tb) == {"orchestrator"}
    assert set(tb["orchestrator"]) == {"token"}
    svc = tb["orchestrator"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", svc)
    assert _plain(tmp_path, TB_HASH) == {
        "serviceApi": {
            "tokenHashes": {"agents-taskboard": hashlib.sha256(svc.encode()).hexdigest()}
        }
    }
    # orchestrator to taskboard: the relay token, the same value in both releases, distinct from svc
    relay = _plain(tmp_path, TB_RELAY)
    assert set(relay) == {"relayToken"}
    assert re.fullmatch(r"[0-9a-f]{64}", relay["relayToken"])
    assert _plain(tmp_path, TB_ORCH) == {"taskboard": {"token": relay["relayToken"]}}
    assert relay["relayToken"] != svc


def test_taskboard_token_pairs_never_rotate(tmp_path):
    bindir = _taskboard_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    for pair in ((TB, TB_HASH), (TB_RELAY, TB_ORCH)):
        for present, absent in (pair, pair[::-1]):
            (tmp_path / absent).unlink()
            (tmp_path / present).write_text("sentinel: keep\n")
            r = _run(tmp_path, bindir)
            assert r.returncode == 1
            assert pair[0] in r.stderr and pair[1] in r.stderr
            assert not (tmp_path / absent).exists()
            assert (tmp_path / present).read_text() == "sentinel: keep\n"
            assert _encrypted(tmp_path) == []
            (tmp_path / absent).write_text("sentinel: keep\n")


def test_taskboard_tokens_not_printed(tmp_path):
    for name, bash_args in (("plain-run", ()), ("traced-run", ("-x",))):
        root = tmp_path / name
        root.mkdir()
        bindir = _taskboard_sandbox(root)
        r = _run(root, bindir, *bash_args)
        assert r.returncode == 0, r.stderr
        svc = _plain(root, TB)["orchestrator"]["token"]
        secrets = [
            svc,
            _plain(root, TB_RELAY)["relayToken"],
            hashlib.sha256(svc.encode()).hexdigest(),
        ]
        for stream in (r.stdout, r.stderr):
            for value in secrets:
                assert value not in stream, f"{name}: a taskboard secret was printed"


def _taskboard_usage_sandbox(tmp_path: Path) -> Path:
    """Every target present except the taskboard's usage token file."""
    bindir = _schedule_sandbox(tmp_path)
    for rel in (SCH, SCH_TOKEN):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("sentinel: keep\n")
    for rel in TB_USAGE_FILES:
        (tmp_path / rel).unlink()
    return bindir


def test_taskboard_usage_token_bootstrapped(tmp_path):
    bindir = _taskboard_usage_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    # the taskboard file is written and the raw tokens Secret re-encrypted, nothing else
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in (TB_USAGE, USG_TOKENS))
    token = _plain(tmp_path, TB_USAGE)["usage"]["token"]
    assert set(_plain(tmp_path, TB_USAGE)) == {"usage"}
    assert re.fullmatch(r"[0-9a-f]{64}", token)
    # the existing line survives and the new token is appended as its own line
    assert _plain(tmp_path, USG_TOKENS) == _manifest(
        "agents-usage-service-tokens", "tokens", f"{EXISTING_USAGE_LINE}\n{token}"
    )


def test_taskboard_usage_token_listed(repo_root):
    text = (repo_root / "helmfile.yaml.gotmpl").read_text()
    match = re.search(r"  - name: agents-taskboard\n(.*?)(?=\n  - name: |\Z)", text, re.DOTALL)
    assert match
    assert TB_USAGE in match.group(1)
    assert (repo_root / TB_USAGE).is_file()


def test_taskboard_usage_token_never_appended_twice(tmp_path):
    bindir = _taskboard_usage_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    # the taskboard file exists now (stub content): the second run touches nothing
    assert (tmp_path / TB_USAGE).read_text() == "sops: stub\n"
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []


def test_taskboard_usage_token_needs_the_tokens_file(tmp_path):
    bindir = _taskboard_usage_sandbox(tmp_path)
    (tmp_path / USG_TOKENS).unlink()
    r = _run(tmp_path, bindir)
    assert r.returncode == 1
    assert USG_TOKENS in r.stderr


def test_taskboard_usage_token_not_printed(tmp_path):
    for name, bash_args in (("plain-run", ()), ("traced-run", ("-x",))):
        root = tmp_path / name
        root.mkdir()
        bindir = _taskboard_usage_sandbox(root)
        r = _run(root, bindir, *bash_args)
        assert r.returncode == 0, r.stderr
        token = _plain(root, TB_USAGE)["usage"]["token"]
        for stream in (r.stdout, r.stderr):
            assert token not in stream, f"{name}: the usage token was printed"
            assert EXISTING_USAGE_LINE not in stream


def test_history_secrets_bootstrapped(tmp_path):
    bindir = _history_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in HISTORY_FILES)
    for rel in HISTORY_FILES:
        assert (tmp_path / rel).read_text() == "sops: stub\n"
    # orchestrator to history: the raw tokens Secret and the orchestrator's copy, the same token
    orch = _plain(tmp_path, HIS_ORCH)
    assert set(orch) == {"admin"}
    assert set(orch["admin"]) == {"history"}
    assert set(orch["admin"]["history"]) == {"token"}
    token = orch["admin"]["history"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", token)
    assert _plain(tmp_path, HIS_TOKENS) == _manifest(
        "agents-history-service-tokens", "tokens", token
    )
    # the orchestrator's discard delivery token: one raw Secret, no newline, its own value
    ingest = _plain(tmp_path, HIS_INGEST)
    value = ingest["stringData"]["token"]
    assert ingest == _manifest("agents-history-ingest", "token", value)
    assert re.fullmatch(r"[0-9a-f]{64}", value)
    assert value != token, "the service and ingest tokens must differ (the service exits 78)"


def test_history_token_pair_never_rotates(tmp_path):
    bindir = _history_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    pair = (HIS_TOKENS, HIS_ORCH)
    for present, absent in (pair, pair[::-1]):
        (tmp_path / absent).unlink()
        (tmp_path / present).write_text("sentinel: keep\n")
        r = _run(tmp_path, bindir)
        assert r.returncode == 1
        assert pair[0] in r.stderr and pair[1] in r.stderr
        assert not (tmp_path / absent).exists()
        assert (tmp_path / present).read_text() == "sentinel: keep\n"
        assert _encrypted(tmp_path) == []
        (tmp_path / absent).write_text("sentinel: keep\n")


def test_history_ingest_token_never_rotates(tmp_path):
    bindir = _history_sandbox(tmp_path)
    for rel in HISTORY_FILES:
        if rel != HIS_INGEST:
            (tmp_path / rel).write_text("sentinel: keep\n")
    assert _run(tmp_path, bindir).returncode == 0
    assert _encrypted(tmp_path) == [HIS_INGEST.replace("/", "_")]
    (tmp_path / "plain" / HIS_INGEST.replace("/", "_")).unlink()
    (tmp_path / HIS_INGEST).write_text("sentinel: keep\n")
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    assert (tmp_path / HIS_INGEST).read_text() == "sentinel: keep\n"


def test_history_tokens_not_printed(tmp_path):
    for name, bash_args in (("plain-run", ()), ("traced-run", ("-x",))):
        root = tmp_path / name
        root.mkdir()
        bindir = _history_sandbox(root)
        r = _run(root, bindir, *bash_args)
        assert r.returncode == 0, r.stderr
        secrets = [
            _plain(root, HIS_ORCH)["admin"]["history"]["token"],
            _plain(root, HIS_INGEST)["stringData"]["token"],
        ]
        for stream in (r.stdout, r.stderr):
            for value in secrets:
                assert value not in stream, f"{name}: a history secret was printed"


def test_vault_secrets_bootstrapped(tmp_path):
    bindir = _vault_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in VAULT_FILES)
    for rel in VAULT_FILES:
        assert (tmp_path / rel).read_text() == "sops: stub\n"
    # orchestrator to vault: the raw tokens Secret and the orchestrator's copy, the same token
    orch = _plain(tmp_path, VLT_ORCH)
    assert set(orch) == {"vault"}
    assert set(orch["vault"]) == {"token"}
    token = orch["vault"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", token)
    assert _plain(tmp_path, VLT_TOKENS) == _manifest("agents-vault-service-tokens", "tokens", token)
    # vault to orchestrator: the vault's own token and the orchestrator's hash of it
    vlt = _plain(tmp_path, VLT)
    assert set(vlt) == {"orchestrator"}
    assert set(vlt["orchestrator"]) == {"token"}
    own = vlt["orchestrator"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", own)
    assert own != token, "the service and orchestrator tokens must differ (serve-service exits 78)"
    assert _plain(tmp_path, VLT_HASH) == {
        "serviceApi": {"tokenHashes": {"agents-vault": hashlib.sha256(own.encode()).hexdigest()}}
    }


def test_vault_token_pairs_never_rotate(tmp_path):
    bindir = _vault_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    for pair in ((VLT_TOKENS, VLT_ORCH), (VLT, VLT_HASH)):
        for present, absent in (pair, pair[::-1]):
            (tmp_path / absent).unlink()
            (tmp_path / present).write_text("sentinel: keep\n")
            r = _run(tmp_path, bindir)
            assert r.returncode == 1
            assert pair[0] in r.stderr and pair[1] in r.stderr
            assert not (tmp_path / absent).exists()
            assert (tmp_path / present).read_text() == "sentinel: keep\n"
            assert _encrypted(tmp_path) == []
            (tmp_path / absent).write_text("sentinel: keep\n")


def test_vault_tokens_not_printed(tmp_path):
    for name, bash_args in (("plain-run", ()), ("traced-run", ("-x",))):
        root = tmp_path / name
        root.mkdir()
        bindir = _vault_sandbox(root)
        r = _run(root, bindir, *bash_args)
        assert r.returncode == 0, r.stderr
        own = _plain(root, VLT)["orchestrator"]["token"]
        secrets = [
            _plain(root, VLT_ORCH)["vault"]["token"],
            own,
            hashlib.sha256(own.encode()).hexdigest(),
        ]
        for stream in (r.stdout, r.stderr):
            for value in secrets:
                assert value not in stream, f"{name}: a vault secret was printed"


@pytest.mark.needs_sops_key
def test_history_token_files_are_consistent():
    tokens = _decrypt(HIS_TOKENS)["stringData"]["tokens"]
    ingest = _decrypt(HIS_INGEST)["stringData"]["token"]
    assert _decrypt(HIS_ORCH)["admin"]["history"]["token"] == tokens
    assert re.fullmatch(r"[0-9a-f]{64}", tokens) and re.fullmatch(r"[0-9a-f]{64}", ingest)
    assert tokens != ingest, "the service and ingest tokens must differ"


def test_app_connector_secrets_bootstrapped(tmp_path):
    bindir = _app_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in APP_FILES)
    app = _plain(tmp_path, APP)
    assert set(app) == {"orchestrator"}
    assert set(app["orchestrator"]) == {"token"}
    svc = app["orchestrator"]["token"]
    assert re.fullmatch(r"[0-9a-f]{64}", svc)
    assert _plain(tmp_path, APP_HASH) == {
        "serviceApi": {
            "tokenHashes": {"agents-app-connector": hashlib.sha256(svc.encode()).hexdigest()}
        }
    }


def test_app_connector_token_pair_never_rotates(tmp_path):
    bindir = _app_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    for present, absent in ((APP, APP_HASH), (APP_HASH, APP)):
        (tmp_path / absent).unlink()
        (tmp_path / present).write_text("sentinel: keep\n")
        r = _run(tmp_path, bindir)
        assert r.returncode == 1
        assert APP in r.stderr and APP_HASH in r.stderr
        assert not (tmp_path / absent).exists()
        assert _encrypted(tmp_path) == []
        (tmp_path / absent).write_text("sentinel: keep\n")


# The delegate token pair is written once through the sops-secret-helper skill, not by
# scripts/bootstrap-secrets.sh; these tests guard the committed encrypted files.
def test_delegate_token_files_encrypted_with_expected_keys():
    for rel, keys in ((TB_DELEGATE, {"delegateTokens"}), (APP_TB, {"taskboard.token"})):
        doc = _load(rel)
        assert doc["sops"]["pgp"], "no pgp recipient"
        found = dict(_leaves({k: v for k, v in doc.items() if k != "sops"}))
        assert set(found) == keys
        assert all(str(v).startswith("ENC[") for v in found.values())


def test_delegate_token_pair_both_or_neither():
    assert (ROOT / TB_DELEGATE).exists() == (ROOT / APP_TB).exists()


def test_delegate_token_differs_from_relay_token_files():
    delegate = _load(TB_DELEGATE)["delegateTokens"]
    connector = _load(APP_TB)["taskboard"]["token"]
    relay = _load(TB_RELAY)["relayToken"]
    orch = _load(TB_ORCH)["taskboard"]["token"]
    assert len({delegate, connector, relay, orch}) == 4
    assert "relayToken" not in _load(TB_DELEGATE)
    assert "relayToken" not in _load(APP_TB)


def test_delegate_tokens_not_printed():
    for rel in (TB_DELEGATE, APP_TB):
        text = (ROOT / rel).read_text()
        assert not re.search(r"\b[0-9a-f]{64}\b", text), f"{rel} holds a plaintext token"
    assert "delegate-token" not in SCRIPT.read_text()


def test_mindmap_secrets_bootstrapped(tmp_path):
    bindir = _mindmap_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in MINDMAP_FILES)
    for rel in MINDMAP_FILES:
        assert (tmp_path / rel).read_text() == "sops: stub\n"
    # mindmap to orchestrator: the raw Secret and the orchestrator's sha256 of the token
    own = _plain(tmp_path, MM_ORCH)["stringData"]["token"]
    assert _plain(tmp_path, MM_ORCH) == _manifest("agents-mindmap-orchestrator-token", "token", own)
    assert re.fullmatch(r"[0-9a-f]{64}", own)
    assert _plain(tmp_path, MM_HASH) == {
        "serviceApi": {"tokenHashes": {"agents-mindmap": hashlib.sha256(own.encode()).hexdigest()}}
    }
    # orchestrator relay to mindmap: the raw Secret and the orchestrator's copy, the same token
    relay = _plain(tmp_path, MM_RELAY_ORCH)
    assert relay == {"mindmap": {"token": relay["mindmap"]["token"]}}
    assert _plain(tmp_path, MM_RELAY) == _manifest(
        "agents-mindmap-relay-token", "token", relay["mindmap"]["token"]
    )
    # mindmap to taskboard delegate: the raw Secret and the taskboard's token list
    tb = _plain(tmp_path, MM_TB_FILE)
    assert set(tb) == {"mindmapTokens"}
    assert _plain(tmp_path, MM_TB) == _manifest(
        "agents-mindmap-taskboard-token", "token", tb["mindmapTokens"]
    )
    tokens = {own, relay["mindmap"]["token"], tb["mindmapTokens"]}
    assert len(tokens) == 3, "one token, one caller, one verifier (invariant 9)"
    assert all(re.fullmatch(r"[0-9a-f]{64}", t) for t in tokens)


def test_mindmap_token_pairs_never_rotate(tmp_path):
    bindir = _mindmap_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    for pair in ((MM_ORCH, MM_HASH), (MM_RELAY, MM_RELAY_ORCH), (MM_TB, MM_TB_FILE)):
        for present, absent in (pair, pair[::-1]):
            (tmp_path / absent).unlink()
            (tmp_path / present).write_text("sentinel: keep\n")
            r = _run(tmp_path, bindir)
            assert r.returncode == 1
            assert pair[0] in r.stderr and pair[1] in r.stderr
            assert not (tmp_path / absent).exists()
            assert (tmp_path / present).read_text() == "sentinel: keep\n"
            assert _encrypted(tmp_path) == []
            (tmp_path / absent).write_text("sentinel: keep\n")


def test_mindmap_tokens_not_printed(tmp_path):
    for name, bash_args in (("plain-run", ()), ("traced-run", ("-x",))):
        root = tmp_path / name
        root.mkdir()
        bindir = _mindmap_sandbox(root)
        r = _run(root, bindir, *bash_args)
        assert r.returncode == 0, r.stderr
        own = _plain(root, MM_ORCH)["stringData"]["token"]
        secrets = [
            own,
            hashlib.sha256(own.encode()).hexdigest(),
            _plain(root, MM_RELAY_ORCH)["mindmap"]["token"],
            _plain(root, MM_TB_FILE)["mindmapTokens"],
        ]
        for stream in (r.stdout, r.stderr):
            for value in secrets:
                assert value not in stream, f"{name}: a mindmap secret was printed"


def test_openwebui_connector_secrets_bootstrapped(tmp_path):
    bindir = _owui_sandbox(tmp_path)
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == sorted(rel.replace("/", "_") for rel in OWUI_FILES)
    own = _plain(tmp_path, OW_ORCH)["stringData"]["token"]
    assert _plain(tmp_path, OW_ORCH) == _manifest(
        "agents-openwebui-connector-orchestrator-token", "token", own
    )
    assert _plain(tmp_path, OW_HASH) == {
        "serviceApi": {
            "tokenHashes": {"agents-openwebui-connector": hashlib.sha256(own.encode()).hexdigest()}
        }
    }
    # One relay Secret read by both the orchestrator and the connector: no second copy anywhere.
    relay = _plain(tmp_path, OW_RELAY)["stringData"]["token"]
    assert _plain(tmp_path, OW_RELAY) == _manifest(
        "agents-openwebui-connector-relay-token", "token", relay
    )
    app = _plain(tmp_path, OW_APP)
    assert app["metadata"]["name"] == "agents-openwebui-connector-app"
    assert set(app["stringData"]) == {"api-key", "signing-key"}
    assert app["stringData"]["signing-key"].startswith("-----BEGIN PRIVATE KEY-----")
    assert len({own, relay, app["stringData"]["api-key"]}) == 3
    # The Open WebUI bot and admin keys cannot be generated: never written by the script.
    assert '"bot-token"' not in SCRIPT.read_text()
    assert '"admin-token"' not in SCRIPT.read_text()


def test_openwebui_connector_secrets_never_rotate(tmp_path):
    bindir = _owui_sandbox(tmp_path)
    assert _run(tmp_path, bindir).returncode == 0
    for f in (tmp_path / "plain").iterdir():
        f.unlink()
    r = _run(tmp_path, bindir)
    assert r.returncode == 0, r.stderr
    assert _encrypted(tmp_path) == []
    for present, absent in ((OW_ORCH, OW_HASH), (OW_HASH, OW_ORCH)):
        (tmp_path / absent).unlink()
        (tmp_path / present).write_text("sentinel: keep\n")
        r = _run(tmp_path, bindir)
        assert r.returncode == 1
        assert OW_ORCH in r.stderr and OW_HASH in r.stderr
        assert _encrypted(tmp_path) == []
        (tmp_path / absent).write_text("sentinel: keep\n")


def test_openwebui_connector_secrets_not_printed(tmp_path):
    for name, bash_args in (("plain-run", ()), ("traced-run", ("-x",))):
        root = tmp_path / name
        root.mkdir()
        bindir = _owui_sandbox(root)
        r = _run(root, bindir, *bash_args)
        assert r.returncode == 0, r.stderr
        app = _plain(root, OW_APP)["stringData"]
        own = _plain(root, OW_ORCH)["stringData"]["token"]
        secrets = [
            own,
            hashlib.sha256(own.encode()).hexdigest(),
            _plain(root, OW_RELAY)["stringData"]["token"],
            app["api-key"],
            app["signing-key"].splitlines()[1],
        ]
        for stream in (r.stdout, r.stderr):
            for value in secrets:
                assert value not in stream, f"{name}: an Open WebUI connector secret was printed"


COMMON = "values/agents-orchestrator/common.yaml"
CLAUDE_CANARY = "CANARY-claude-0001"


def _expiry_sandbox(tmp_path: Path) -> tuple[Path, bytes]:
    """Every target present except ORCH; a real yq edits a copy of the orchestrator common.yaml."""
    bindir = _schedule_sandbox(tmp_path)
    real_yq = shutil.which("yq")
    if real_yq is None and shutil.which("mise"):
        out = subprocess.run(["mise", "which", "yq"], capture_output=True, text=True, check=False)
        real_yq = out.stdout.strip() or None
    if not real_yq:
        pytest.skip("no real yq on PATH (mise install pins it)")
    (bindir / "yq").unlink()
    (bindir / "yq").symlink_to(real_yq)
    (tmp_path / ORCH).unlink()
    shutil.copy(ROOT / COMMON, tmp_path / COMMON)
    b64 = base64.b64encode(CLAUDE_CANARY.encode()).decode()
    (bindir / "kubectl").write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        "  *jsonpath*) printf '%s' '" + b64 + "' ;;\n"
        '  *) echo \'{"items":[{"data":{"CLAUDE_CODE_OAUTH_TOKEN":"x"},'
        '"metadata":{"name":"claude"}}]}\'\n'
        "      ;;\n"
        "esac\n"
    )
    (bindir / "kubectl").chmod(0o755)
    return bindir, (tmp_path / COMMON).read_bytes()


def _run_minted(tmp_path: Path, bindir: Path, minted: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("BASH_ENV", "ENV")}
    env["PATH"] = f"{bindir}:/usr/bin:/bin"
    env.pop("CLAUDE_CREDENTIAL_MINTED_AT", None)
    if minted is not None:
        env["CLAUDE_CREDENTIAL_MINTED_AT"] = minted
    return subprocess.run(
        ["bash", str(tmp_path / "scripts" / "bootstrap-secrets.sh")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_bootstrap_records_claude_expiry_from_minted_date(tmp_path):
    bindir, before = _expiry_sandbox(tmp_path)
    original = yaml.safe_load(before)
    r = _run_minted(tmp_path, bindir, "2026-10-23")
    assert r.returncode == 0, r.stderr
    text = (tmp_path / COMMON).read_text()
    doc = yaml.safe_load(text)
    assert doc["claude"]["credentialExpiresAt"] == "2027-10-23T00:00:00Z"
    original["claude"]["credentialExpiresAt"] = "2027-10-23T00:00:00Z"
    assert doc == original
    assert "# Release tag X.Y.Z (git tag vX.Y.Z), never a sha7" in text
    assert "claude credential end recorded: 2027-10-23T00:00:00Z (minted 2026-10-23" in r.stderr


def test_bootstrap_records_claude_expiry_default_today(tmp_path):
    bindir, _ = _expiry_sandbox(tmp_path)
    r = _run_minted(tmp_path, bindir, None)
    assert r.returncode == 0, r.stderr
    expected = (datetime.now(UTC).date() + timedelta(days=365)).isoformat() + "T00:00:00Z"
    assert (
        yaml.safe_load((tmp_path / COMMON).read_text())["claude"]["credentialExpiresAt"] == expected
    )


def test_bootstrap_bad_minted_date_refused(tmp_path):
    bindir, before = _expiry_sandbox(tmp_path)
    r = _run_minted(tmp_path, bindir, "23.10.2026")
    assert r.returncode == 1
    assert "CLAUDE_CREDENTIAL_MINTED_AT must be YYYY-MM-DD" in r.stderr
    assert not (tmp_path / ORCH).exists()
    assert (tmp_path / COMMON).read_bytes() == before


def test_bootstrap_impossible_minted_date_refused(tmp_path):
    bindir, before = _expiry_sandbox(tmp_path)
    r = _run_minted(tmp_path, bindir, "2026-13-45")
    assert r.returncode == 1
    assert "CLAUDE_CREDENTIAL_MINTED_AT" in r.stderr
    assert not (tmp_path / ORCH).exists()
    assert (tmp_path / COMMON).read_bytes() == before


def test_existing_orchestrator_file_leaves_expiry_untouched(tmp_path):
    bindir, before = _expiry_sandbox(tmp_path)
    (tmp_path / ORCH).write_text("sentinel: keep\n")
    r = _run_minted(tmp_path, bindir, "2026-10-23")
    assert r.returncode == 0, r.stderr
    assert (tmp_path / COMMON).read_bytes() == before


def test_bootstrap_expiry_never_prints_token(tmp_path):
    bindir, _ = _expiry_sandbox(tmp_path)
    r = _run_minted(tmp_path, bindir, "2026-10-23")
    assert r.returncode == 0, r.stderr
    b64 = base64.b64encode(CLAUDE_CANARY.encode()).decode()
    for stream in (r.stdout, r.stderr):
        assert CLAUDE_CANARY not in stream
        assert b64 not in stream
