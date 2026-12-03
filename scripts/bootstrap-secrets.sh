#!/usr/bin/env bash
# Creates the SOPS-encrypted secrets files the releases need.
# The orchestrator file has the chart values shape (claude.token, masterKey.value); when it writes
# that file it also records claude.credentialExpiresAt in values/agents-orchestrator/common.yaml.
# Values only ever travel between processes (pipes, env of a single command);
# nothing is echoed, traced or written to disk unencrypted.
# A target that already exists is never touched, so re-running never rotates.
set -euo pipefail
# Off even when the caller turned xtrace on, so no value reaches a trace.
set +x

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

ORCH_FILE="values/agents-orchestrator/default.secrets.yaml"
ORCH_VALUES_FILE="values/agents-orchestrator/common.yaml"
DB_FILE="values/agents-orchestrator-db/default.secrets.yaml"
WH_FILE="values/agents-webhook/default.secrets.yaml"
WH_TOKEN_FILE="values/agents-orchestrator/service-token-agents-webhook.secrets.yaml"
SCH_FILE="values/agents-schedule/default.secrets.yaml"
SCH_TOKEN_FILE="values/agents-orchestrator/service-token-agents-schedule.secrets.yaml"
MX_FILE="values/agents-matrix-connector/default.secrets.yaml"
MX_TOKEN_FILE="values/agents-orchestrator/service-token-agents-matrix-connector.secrets.yaml"
CHAT_FILE="values/agents-orchestrator/chat-token.secrets.yaml"
CHAT_HASH_FILE="values/agents-matrix-connector/agent-token.secrets.yaml"
USG_FILE="values/agents-usage/default.secrets.yaml"
USG_HASH_FILE="values/agents-orchestrator/service-token-agents-usage.secrets.yaml"
USG_TOKENS_FILE="values/agents-usage/raw/service-tokens.agents-usage.pre.secrets.yaml"
USG_ORCH_FILE="values/agents-orchestrator/usage-token.secrets.yaml"
USG_INGEST_FILE="values/agents-usage/raw/ingest-token.agents-usage.pre.secrets.yaml"
TB_USAGE_FILE="values/agents-taskboard/usage-token.secrets.yaml"
TB_FILE="values/agents-taskboard/default.secrets.yaml"
TB_HASH_FILE="values/agents-orchestrator/service-token-agents-taskboard.secrets.yaml"
TB_RELAY_FILE="values/agents-taskboard/relay-token.secrets.yaml"
TB_ORCH_FILE="values/agents-orchestrator/taskboard-token.secrets.yaml"
HIS_TOKENS_FILE="values/agents-history/raw/service-tokens.agents-history.pre.secrets.yaml"
HIS_ORCH_FILE="values/agents-orchestrator/history-token.secrets.yaml"
HIS_INGEST_FILE="values/agents-history/raw/ingest-token.agents-history.pre.secrets.yaml"
APP_FILE="values/agents-app-connector/default.secrets.yaml"
APP_HASH_FILE="values/agents-orchestrator/service-token-agents-app-connector.secrets.yaml"
VLT_FILE="values/agents-vault/default.secrets.yaml"
VLT_HASH_FILE="values/agents-orchestrator/service-token-agents-vault.secrets.yaml"
VLT_TOKENS_FILE="values/agents-vault/raw/service-tokens.agents-vault.pre.secrets.yaml"
VLT_ORCH_FILE="values/agents-orchestrator/vault-token.secrets.yaml"
MM_ORCH_FILE="values/agents-mindmap/raw/orchestrator-token.agents-mindmap.pre.secrets.yaml"
MM_HASH_FILE="values/agents-orchestrator/service-token-agents-mindmap.secrets.yaml"
MM_RELAY_FILE="values/agents-mindmap/raw/relay-token.agents-mindmap.pre.secrets.yaml"
MM_RELAY_ORCH_FILE="values/agents-orchestrator/mindmap-token.secrets.yaml"
MM_TB_RAW_FILE="values/agents-mindmap/raw/taskboard-token.agents-mindmap.pre.secrets.yaml"
MM_TB_FILE="values/agents-taskboard/mindmap-token.secrets.yaml"
OW_ORCH_FILE="values/agents-openwebui-connector/raw/orchestrator-token.agents-openwebui-connector.pre.secrets.yaml"
OW_HASH_FILE="values/agents-orchestrator/service-token-agents-openwebui-connector.secrets.yaml"
OW_RELAY_FILE="values/agents-orchestrator/raw/relay-token.agents-orchestrator.pre.secrets.yaml"
OW_APP_FILE="values/agents-openwebui-connector/raw/app.agents-openwebui-connector.pre.secrets.yaml"
TOKEN_KEY="${BOOTSTRAP_TOKEN_KEY:-CLAUDE_CODE_OAUTH_TOKEN}"
# Namespaces searched in order; the first holding the key name wins (tatara, magic-trainer, mtg-engine).
read -r -a NAMESPACES <<<"${BOOTSTRAP_NAMESPACES:-tatara magic-trainer mtg-engine}"
INFRA_HELMFILE="${INFRA_HELMFILE:-$HOME/Documents/infrastructure/code/helmfile}"
DB_SOURCE="${DB_SOURCE:-$INFRA_HELMFILE/helmfiles/media/values/jellystat-database/default.secrets.yaml}"

die() {
  echo "ERROR: $*" >&2
  exit 1
}

# encrypt_to <target>: plaintext JSON on stdin, SOPS yaml written to <target>.
# --filename-override makes sops apply the creation rule for the final path.
encrypt_to() {
  local target="$1" tmp
  mkdir -p "$(dirname "$target")"
  tmp="$(mktemp "$target.XXXXXX")"
  if sops --encrypt --filename-override "$target" \
    --input-type json --output-type yaml /dev/stdin >"$tmp"; then
    mv "$tmp" "$target"
  else
    rm -f "$tmp"
    die "encryption of $target failed"
  fi
}

find_token_secret() {
  local ns name
  for ns in "${NAMESPACES[@]}"; do
    name="$(kubectl -n "$ns" get secrets -o json |
      jq -r --arg k "$TOKEN_KEY" '.items[] | select(.data | has($k)) | .metadata.name' |
      head -n 1)" || name=""
    if [[ -n "$name" ]]; then
      FOUND_NS="$ns"
      FOUND_SECRET="$name"
      return 0
    fi
  done
  return 1
}

# claude_expiry: prints CLAUDE_CREDENTIAL_MINTED_AT (YYYY-MM-DD, default today UTC) + 365 days as
# YYYY-MM-DDT00:00:00Z; dies on a malformed date. jq only, so it runs on macOS and Linux.
claude_expiry() {
  local minted="${CLAUDE_CREDENTIAL_MINTED_AT:-$(date -u +%Y-%m-%d)}"
  [[ "$minted" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || die "CLAUDE_CREDENTIAL_MINTED_AT must be YYYY-MM-DD"
  jq -rn --arg d "$minted" '($d + "T00:00:00Z" | fromdateiso8601) + 365 * 86400 | todateiso8601' ||
    die "CLAUDE_CREDENTIAL_MINTED_AT is not a valid date"
}

# record_claude_expiry <instant>: writes claude.credentialExpiresAt into ORCH_VALUES_FILE with
# yq -i (comments kept) and prints only the date to stderr.
record_claude_expiry() {
  local instant="$1"
  EXPIRES="$instant" yq -i '.claude.credentialExpiresAt = strenv(EXPIRES)' "$ORCH_VALUES_FILE" ||
    die "writing claude.credentialExpiresAt into $ORCH_VALUES_FILE failed"
  echo "claude credential end recorded: $instant (minted ${CLAUDE_CREDENTIAL_MINTED_AT:-$(date -u +%Y-%m-%d)} + 365 days)" >&2
}

bootstrap_orchestrator() {
  [[ -e "$ORCH_FILE" ]] && return 0
  local FOUND_NS FOUND_SECRET oauth_value key_value expires
  # Before the token is read: a bad CLAUDE_CREDENTIAL_MINTED_AT writes nothing.
  expires="$(claude_expiry)" || exit 1
  find_token_secret || die "no secret with key $TOKEN_KEY in namespaces: ${NAMESPACES[*]}"
  oauth_value="$(kubectl -n "$FOUND_NS" get secret "$FOUND_SECRET" \
    -o jsonpath="{.data['$TOKEN_KEY']}" | base64 -d)"
  [[ -n "$oauth_value" ]] || die "secret $FOUND_NS/$FOUND_SECRET holds an empty $TOKEN_KEY"
  key_value="$(openssl rand -hex 32)"
  OAUTH_VALUE="$oauth_value" KEY_VALUE="$key_value" \
    jq -n '{claude: {token: $ENV.OAUTH_VALUE}, masterKey: {value: $ENV.KEY_VALUE}}' |
    encrypt_to "$ORCH_FILE"
  record_claude_expiry "$expires"
}

bootstrap_database() {
  [[ -e "$DB_FILE" ]] && return 0
  [[ -f "$DB_SOURCE" ]] || die "backup credentials source not found: $DB_SOURCE"
  sops --decrypt "$DB_SOURCE" |
    yq -o=json '{"backups": {"s3": {"accessKey": .backups.s3.accessKey, "secretKey": .backups.s3.secretKey}}}' |
    encrypt_to "$DB_FILE"
}

# bootstrap_service_token <service> <service file> <orchestrator hash file>:
# both files or neither. One service token (its sha256 goes to the orchestrator).
# Never rotates, never half-writes.
bootstrap_service_token() {
  local service="$1" svc_file="$2" hash_file="$3" svc digest
  if [[ -e "$svc_file" && -e "$hash_file" ]]; then return 0; fi
  if [[ -e "$svc_file" || -e "$hash_file" ]]; then
    die "exactly one of $svc_file and $hash_file exists; refusing to rotate or half-write"
  fi
  svc="$(openssl rand -hex 32)"
  digest="$(printf '%s' "$svc" | openssl dgst -sha256 -r | cut -d' ' -f1)"
  # agents-webhook also gets its endpoint-secret AES-256-GCM key (base64 of 32 random bytes).
  if [[ "$service" == "agents-webhook" ]]; then
    SVC="$svc" EK="$(openssl rand 32 | base64 | tr -d '\n')" \
      jq -n '{orchestrator: {token: $ENV.SVC}, endpointKey: $ENV.EK}' |
      encrypt_to "$svc_file"
  else
    SVC="$svc" jq -n '{orchestrator: {token: $ENV.SVC}}' |
      encrypt_to "$svc_file"
  fi
  if ! DIGEST="$digest" SERVICE="$service" \
    jq -n '{serviceApi: {tokenHashes: {($ENV.SERVICE): $ENV.DIGEST}}}' |
    encrypt_to "$hash_file"; then
    rm -f "$svc_file"
    die "writing $hash_file failed; removed $svc_file"
  fi
}

# bootstrap_matrix_connector: both files or neither. Needs MATRIX_CONNECTOR_TOKEN_FILE
# (path to a file holding the Matrix access token) only when it has to write.
# One service token (its sha256 goes to the orchestrator). Never rotates, never half-writes.
bootstrap_matrix_connector() {
  local svc digest matrix
  if [[ -e "$MX_FILE" && -e "$MX_TOKEN_FILE" ]]; then return 0; fi
  if [[ -e "$MX_FILE" || -e "$MX_TOKEN_FILE" ]]; then
    die "exactly one of $MX_FILE and $MX_TOKEN_FILE exists; refusing to rotate or half-write"
  fi
  [[ -n "${MATRIX_CONNECTOR_TOKEN_FILE:-}" && -s "$MATRIX_CONNECTOR_TOKEN_FILE" ]] ||
    die "MATRIX_CONNECTOR_TOKEN_FILE must name a non-empty file holding the Matrix access token"
  matrix="$(tr -d '\r\n' <"$MATRIX_CONNECTOR_TOKEN_FILE")"
  [[ -n "$matrix" ]] || die "MATRIX_CONNECTOR_TOKEN_FILE holds an empty token"
  svc="$(openssl rand -hex 32)"
  digest="$(printf '%s' "$svc" | openssl dgst -sha256 -r | cut -d' ' -f1)"
  SVC="$svc" MATRIX="$matrix" \
    jq -n '{orchestrator: {token: $ENV.SVC}, matrix: {accessToken: $ENV.MATRIX}}' |
    encrypt_to "$MX_FILE"
  if ! DIGEST="$digest" \
    jq -n '{serviceApi: {tokenHashes: {"agents-matrix-connector": $ENV.DIGEST}}}' |
    encrypt_to "$MX_TOKEN_FILE"; then
    rm -f "$MX_FILE"
    die "writing $MX_TOKEN_FILE failed; removed $MX_FILE"
  fi
}

# bootstrap_chat_token: both files or neither. The chat token the orchestrator sends to the
# connector's agent listener; the connector gets only its sha256. Never rotates, never half-writes.
bootstrap_chat_token() {
  local chat digest
  if [[ -e "$CHAT_FILE" && -e "$CHAT_HASH_FILE" ]]; then return 0; fi
  if [[ -e "$CHAT_FILE" || -e "$CHAT_HASH_FILE" ]]; then
    die "exactly one of $CHAT_FILE and $CHAT_HASH_FILE exists; refusing to rotate or half-write"
  fi
  chat="$(openssl rand -hex 32)"
  digest="$(printf '%s' "$chat" | openssl dgst -sha256 -r | cut -d' ' -f1)"
  CHAT="$chat" jq -n '{chat: {token: $ENV.CHAT}}' |
    encrypt_to "$CHAT_FILE"
  if ! DIGEST="$digest" jq -n '{agentApi: {tokenSha256: $ENV.DIGEST}}' |
    encrypt_to "$CHAT_HASH_FILE"; then
    rm -f "$CHAT_FILE"
    die "writing $CHAT_HASH_FILE failed; removed $CHAT_FILE"
  fi
}

# bootstrap_usage_token: both files or neither. The token the orchestrator sends to the usage
# service port: the raw Secret agents-usage-service-tokens (key tokens, one token per line, applied
# by the agents-usage release hook) and the orchestrator's copy (usage.token). Never rotates,
# never half-writes.
bootstrap_usage_token() {
  local token
  if [[ -e "$USG_TOKENS_FILE" && -e "$USG_ORCH_FILE" ]]; then return 0; fi
  if [[ -e "$USG_TOKENS_FILE" || -e "$USG_ORCH_FILE" ]]; then
    die "exactly one of $USG_TOKENS_FILE and $USG_ORCH_FILE exists; refusing to rotate or half-write"
  fi
  token="$(openssl rand -hex 32)"
  TOKEN="$token" jq -n '{
      apiVersion: "v1", kind: "Secret", metadata: {name: "agents-usage-service-tokens"},
      type: "Opaque", stringData: {tokens: $ENV.TOKEN}}' |
    encrypt_to "$USG_TOKENS_FILE"
  if ! TOKEN="$token" jq -n '{usage: {token: $ENV.TOKEN}}' |
    encrypt_to "$USG_ORCH_FILE"; then
    rm -f "$USG_TOKENS_FILE"
    die "writing $USG_ORCH_FILE failed; removed $USG_TOKENS_FILE"
  fi
}

# bootstrap_taskboard_usage_token: both files or neither. The token the taskboard's autostart gate
# sends to the usage service listener (S-51): a new line appended to key tokens of the raw Secret
# agents-usage-service-tokens (the orchestrator's existing line is kept; the decrypted list stays
# in a shell variable and goes straight into the re-encryption) and the taskboard's copy
# (usage.token). The taskboard file is the marker: present means done, so re-running never adds a
# second line. agents-usage reads its tokens file at start, so it needs a restart after the apply.
bootstrap_taskboard_usage_token() {
  local token current updated
  [[ -e "$TB_USAGE_FILE" ]] && return 0
  [[ -e "$USG_TOKENS_FILE" ]] || die "$USG_TOKENS_FILE is missing; run bootstrap_usage_token first"
  current="$(sops --decrypt --output-type json "$USG_TOKENS_FILE")" ||
    die "decrypting $USG_TOKENS_FILE failed"
  token="$(openssl rand -hex 32)"
  updated="$(CURRENT="$current" TOKEN="$token" jq -n '
      ($ENV.CURRENT | fromjson) as $doc
      | $doc | .stringData.tokens = (($doc.stringData.tokens | rtrimstr("\n")) + "\n" + $ENV.TOKEN)')" ||
    die "building the new tokens list failed"
  TOKEN="$token" jq -n '{usage: {token: $ENV.TOKEN}}' |
    encrypt_to "$TB_USAGE_FILE"
  if ! encrypt_to "$USG_TOKENS_FILE" <<<"$updated"; then
    rm -f "$TB_USAGE_FILE"
    die "re-encrypting $USG_TOKENS_FILE failed; removed $TB_USAGE_FILE"
  fi
}

# bootstrap_usage_ingest_token: one raw Secret agents-usage-ingest (key token) holding the single
# shared token the agents' wrapper sends to the usage ingest port (CCW_USAGE_TOKEN). No trailing
# newline, so the value works as a tokens file line and as an env value. Never rotates.
bootstrap_usage_ingest_token() {
  [[ -e "$USG_INGEST_FILE" ]] && return 0
  TOKEN="$(openssl rand -hex 32)" jq -n '{
      apiVersion: "v1", kind: "Secret", metadata: {name: "agents-usage-ingest"},
      type: "Opaque", stringData: {token: $ENV.TOKEN}}' |
    encrypt_to "$USG_INGEST_FILE"
}

# bootstrap_taskboard_relay_token: both files or neither. The token the orchestrator's taskboard
# relay sends to the taskboard service listener (relayToken there, taskboard.token on the
# orchestrator); distinct from the notifier's service token. Never rotates, never half-writes.
bootstrap_taskboard_relay_token() {
  local token
  if [[ -e "$TB_RELAY_FILE" && -e "$TB_ORCH_FILE" ]]; then return 0; fi
  if [[ -e "$TB_RELAY_FILE" || -e "$TB_ORCH_FILE" ]]; then
    die "exactly one of $TB_RELAY_FILE and $TB_ORCH_FILE exists; refusing to rotate or half-write"
  fi
  token="$(openssl rand -hex 32)"
  TOKEN="$token" jq -n '{relayToken: $ENV.TOKEN}' |
    encrypt_to "$TB_RELAY_FILE"
  if ! TOKEN="$token" jq -n '{taskboard: {token: $ENV.TOKEN}}' |
    encrypt_to "$TB_ORCH_FILE"; then
    rm -f "$TB_RELAY_FILE"
    die "writing $TB_ORCH_FILE failed; removed $TB_RELAY_FILE"
  fi
}

# bootstrap_history_token: both files or neither. The token the orchestrator's history relay sends
# to the history service listener: the raw Secret agents-history-service-tokens (key tokens, one
# token per line, applied by the agents-history release hook) and the orchestrator's copy
# (admin.history.token, ORCH_HISTORY_TOKEN). Never rotates, never half-writes.
bootstrap_history_token() {
  local token
  if [[ -e "$HIS_TOKENS_FILE" && -e "$HIS_ORCH_FILE" ]]; then return 0; fi
  if [[ -e "$HIS_TOKENS_FILE" || -e "$HIS_ORCH_FILE" ]]; then
    die "exactly one of $HIS_TOKENS_FILE and $HIS_ORCH_FILE exists; refusing to rotate or half-write"
  fi
  token="$(openssl rand -hex 32)"
  TOKEN="$token" jq -n '{
      apiVersion: "v1", kind: "Secret", metadata: {name: "agents-history-service-tokens"},
      type: "Opaque", stringData: {tokens: $ENV.TOKEN}}' |
    encrypt_to "$HIS_TOKENS_FILE"
  if ! TOKEN="$token" jq -n '{admin: {history: {token: $ENV.TOKEN}}}' |
    encrypt_to "$HIS_ORCH_FILE"; then
    rm -f "$HIS_TOKENS_FILE"
    die "writing $HIS_ORCH_FILE failed; removed $HIS_TOKENS_FILE"
  fi
}

# bootstrap_history_ingest_token: one raw Secret agents-history-ingest (key token) holding the token
# the orchestrator sends to the history ingest listener when it delivers a discarded session. A value
# of its own, different from the service token (the service exits 78 otherwise). No trailing newline,
# so the value works as a tokens file line and as an env value. Never rotates.
bootstrap_history_ingest_token() {
  [[ -e "$HIS_INGEST_FILE" ]] && return 0
  TOKEN="$(openssl rand -hex 32)" jq -n '{
      apiVersion: "v1", kind: "Secret", metadata: {name: "agents-history-ingest"},
      type: "Opaque", stringData: {token: $ENV.TOKEN}}' |
    encrypt_to "$HIS_INGEST_FILE"
}

# bootstrap_vault_token: both files or neither. The token the orchestrator sends to the vault
# service listener: the raw Secret agents-vault-service-tokens (key tokens, applied by the
# agents-vault release hook) and the orchestrator's copy (vault.token, stage 2). Generated
# independently of the vault's own orchestrator token, so the two differ as serve-service
# requires. Never rotates, never half-writes.
bootstrap_vault_token() {
  local token
  if [[ -e "$VLT_TOKENS_FILE" && -e "$VLT_ORCH_FILE" ]]; then return 0; fi
  if [[ -e "$VLT_TOKENS_FILE" || -e "$VLT_ORCH_FILE" ]]; then
    die "exactly one of $VLT_TOKENS_FILE and $VLT_ORCH_FILE exists; refusing to rotate or half-write"
  fi
  token="$(openssl rand -hex 32)"
  TOKEN="$token" jq -n '{
      apiVersion: "v1", kind: "Secret", metadata: {name: "agents-vault-service-tokens"},
      type: "Opaque", stringData: {tokens: $ENV.TOKEN}}' |
    encrypt_to "$VLT_TOKENS_FILE"
  if ! TOKEN="$token" jq -n '{vault: {token: $ENV.TOKEN}}' |
    encrypt_to "$VLT_ORCH_FILE"; then
    rm -f "$VLT_TOKENS_FILE"
    die "writing $VLT_ORCH_FILE failed; removed $VLT_TOKENS_FILE"
  fi
}

# bootstrap_mindmap_pair <raw file> <raw Secret name> <peer file> <peer jq program>:
# both files or neither. One new token goes to the raw Secret (key token) agents-mindmap reads and
# to the peer file; the peer program gets it as $ENV.TOKEN (peers hold a hash, the orchestrator's
# copy or the taskboard's list). Never rotates, never half-writes.
bootstrap_mindmap_pair() {
  local raw_file="$1" secret_name="$2" peer_file="$3" peer_program="$4" tk
  if [[ -e "$raw_file" && -e "$peer_file" ]]; then return 0; fi
  if [[ -e "$raw_file" || -e "$peer_file" ]]; then
    die "exactly one of $raw_file and $peer_file exists; refusing to rotate or half-write"
  fi
  tk="$(openssl rand -hex 32)"
  TOKEN="$tk" NAME="$secret_name" jq -n '{
      apiVersion: "v1", kind: "Secret", metadata: {name: $ENV.NAME},
      type: "Opaque", stringData: {token: $ENV.TOKEN}}' |
    encrypt_to "$raw_file"
  if ! TOKEN="$tk" DIGEST="$(printf '%s' "$tk" | openssl dgst -sha256 -r | cut -d' ' -f1)" \
    jq -n "$peer_program" |
    encrypt_to "$peer_file"; then
    rm -f "$raw_file"
    die "writing $peer_file failed; removed $raw_file"
  fi
}

# bootstrap_mindmap: the three tokens of agents-mindmap, each its own value (secrets invariant 9):
# mindmap to orchestrator (the orchestrator holds the sha256), the orchestrator relay to mindmap
# (the orchestrator's copy lands with the relay wiring) and mindmap to the taskboard delegate
# listener (the taskboard's mindmapTokens). No mindmap delegate token: that listener has no caller.
bootstrap_mindmap() {
  bootstrap_mindmap_pair "$MM_ORCH_FILE" agents-mindmap-orchestrator-token "$MM_HASH_FILE" \
    '{serviceApi: {tokenHashes: {"agents-mindmap": $ENV.DIGEST}}}'
  bootstrap_mindmap_pair "$MM_RELAY_FILE" agents-mindmap-relay-token "$MM_RELAY_ORCH_FILE" \
    '{mindmap: {token: $ENV.TOKEN}}'
  bootstrap_mindmap_pair "$MM_TB_RAW_FILE" agents-mindmap-taskboard-token "$MM_TB_FILE" \
    '{mindmapTokens: $ENV.TOKEN}'
}

# bootstrap_openwebui_connector: the secrets of agents-openwebui-connector that can be generated.
# Connector to orchestrator: a raw Secret plus the orchestrator's sha256. Orchestrator to connector
# (the relay bearer): ONE raw Secret, applied with the orchestrator release (which starts first) and
# read by both the orchestrator (ORCH_OPENWEBUI_TOKEN) and the connector (OWUI_RELAY_TOKEN). The App
# identity: a random api key and an Ed25519 private key, one raw Secret. The Open WebUI bot and admin
# keys come from Open WebUI itself and cannot be generated: they are a manual Secret
# (agents-openwebui-connector-webui, keys bot-token and admin-token; see README).
bootstrap_openwebui_connector() {
  bootstrap_mindmap_pair "$OW_ORCH_FILE" agents-openwebui-connector-orchestrator-token "$OW_HASH_FILE" \
    '{serviceApi: {tokenHashes: {"agents-openwebui-connector": $ENV.DIGEST}}}'
  if [[ ! -e "$OW_RELAY_FILE" ]]; then
    TOKEN="$(openssl rand -hex 32)" NAME=agents-openwebui-connector-relay-token jq -n '{
        apiVersion: "v1", kind: "Secret", metadata: {name: $ENV.NAME},
        type: "Opaque", stringData: {token: $ENV.TOKEN}}' |
      encrypt_to "$OW_RELAY_FILE"
  fi
  if [[ ! -e "$OW_APP_FILE" ]]; then
    API_KEY="$(openssl rand -hex 32)" SIGNING_KEY="$(openssl genpkey -algorithm ed25519)" \
      NAME=agents-openwebui-connector-app jq -n '{
        apiVersion: "v1", kind: "Secret", metadata: {name: $ENV.NAME},
        type: "Opaque", stringData: {"api-key": $ENV.API_KEY, "signing-key": $ENV.SIGNING_KEY}}' |
      encrypt_to "$OW_APP_FILE"
  fi
}

bootstrap_orchestrator
bootstrap_database
bootstrap_service_token agents-webhook "$WH_FILE" "$WH_TOKEN_FILE"
bootstrap_service_token agents-schedule "$SCH_FILE" "$SCH_TOKEN_FILE"
bootstrap_matrix_connector
bootstrap_chat_token
bootstrap_service_token agents-usage "$USG_FILE" "$USG_HASH_FILE"
bootstrap_usage_token
bootstrap_taskboard_usage_token
bootstrap_usage_ingest_token
bootstrap_service_token agents-taskboard "$TB_FILE" "$TB_HASH_FILE"
bootstrap_taskboard_relay_token
bootstrap_history_token
bootstrap_history_ingest_token
bootstrap_service_token agents-app-connector "$APP_FILE" "$APP_HASH_FILE"
bootstrap_service_token agents-vault "$VLT_FILE" "$VLT_HASH_FILE"
bootstrap_vault_token
bootstrap_mindmap
bootstrap_openwebui_connector
echo "secrets bootstrap done (existing files left untouched)" >&2
