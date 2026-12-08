#!/bin/sh
# Creates (once) a Grafana service account with the Viewer role and writes a fresh token for it to
# /secrets/grafana-token. mcp-grafana reads that file, so it never holds admin credentials.
set -eu
G=http://grafana:3000
AUTH="admin:${GF_ADMIN_PASSWORD}"
until curl -fsS "$G/api/health" >/dev/null 2>&1; do sleep 1; done
id=$(curl -fsS -u "$AUTH" "$G/api/serviceaccounts/search?query=investigator" | sed -n 's/.*"id":\([0-9]*\).*/\1/p' | head -n1)
if [ -z "$id" ]; then
  id=$(curl -fsS -u "$AUTH" -H 'Content-Type: application/json' \
    -d '{"name":"investigator","role":"Viewer","isDisabled":false}' "$G/api/serviceaccounts" \
    | sed -n 's/.*"id":\([0-9]*\).*/\1/p' | head -n1)
fi
key=$(curl -fsS -u "$AUTH" -H 'Content-Type: application/json' -d "{\"name\":\"investigator-$(date +%s)\"}" \
  "$G/api/serviceaccounts/$id/tokens" | sed -n 's/.*"key":"\([^"]*\)".*/\1/p')
[ -n "$key" ]
umask 077
printf '%s' "$key" > /secrets/grafana-token
chown "${TOKEN_OWNER_UID:-1000}" /secrets/grafana-token  # the uid mcp-grafana runs as
echo "viewer service account $id ready"
