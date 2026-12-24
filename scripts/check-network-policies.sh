#!/usr/bin/env bash
# Proves that Cilium enforces NetworkPolicies (talos/README.md): a throwaway
# pod in a sandbox on each node tries allowed and blocked targets.
# Blocked means the connect timed out. Exits 1 on any failure.
#
#   ./scripts/check-network-policies.sh [codex-agents|antigravity-agents|t3-code-agents|grok-bot]
set -euo pipefail

NS=${1:-claude-agents}
# grok-bot is no PostgreSQL client.
PG=open; [ "$NS" != grok-bot ] || PG=blocked
RUN="netpol-check-$$"
IMAGE=curlimages/curl:8.17.0
# A LAN host no rule names: the Pi, from PI_IP in the environment or .env;
# skipped without it.
ENV_FILE="$(dirname "$0")/../.env"
if [ -z "${PI_IP:-}" ] && [ -f "$ENV_FILE" ]; then
  PI_IP=$(sed -n 's/^PI_IP=\([^ #]*\).*/\1/p' "$ENV_FILE" | tr -d "\"'" | sed -n 1p)
fi
PI_IP=${PI_IP:-}
[ -n "$PI_IP" ] || echo "skip LAN host check (Raspberry Pi): PI_IP is not set and not in .env"

cleanup() { kubectl -n "$NS" delete pod -l "netpol-check=$RUN" --ignore-not-found --wait=false >/dev/null 2>&1 || true; }
trap cleanup EXIT

# Without its agent a node starts no new pods, and policy changes stop
# reaching it.
status=$(kubectl -n kube-system get daemonset cilium \
  -o jsonpath='{.status.desiredNumberScheduled} {.status.numberReady}') || {
  echo "FAIL no cilium DaemonSet in kube-system"; exit 1; }
read -r desired ready <<<"$status"
if [ -z "$desired" ] || [ "$desired" = 0 ] || [ "$desired" != "$ready" ]; then
  echo "FAIL cilium agents ready: $ready/$desired"; exit 1
fi
echo "ok   cilium agents ready: $ready/$desired"

fail=0
for node in $(kubectl get nodes -o jsonpath='{.items[*].metadata.name}'); do
  pod="$RUN-$node"
  # A small request, so the pod fits even on a node whose requests are full
  # (nodeName skips the scheduler; the kubelet would refuse the 512Mi default).
  kubectl -n "$NS" run "$pod" --image="$IMAGE" --restart=Never \
    --labels="app=netpol-check,netpol-check=$RUN" --override-type=strategic \
    --overrides="{\"apiVersion\":\"v1\",\"spec\":{\"nodeName\":\"$node\",\"containers\":[{\"name\":\"$pod\",\"resources\":{\"requests\":{\"cpu\":\"10m\",\"memory\":\"64Mi\"},\"limits\":{\"memory\":\"64Mi\"}}}]}}" \
    --command -- sleep 300 >/dev/null
  if ! kubectl -n "$NS" wait --for=condition=Ready "pod/$pod" --timeout=120s >/dev/null; then
    echo "FAIL no test pod on $node"; fail=1; continue
  fi
  echo "== from a pod on $node"
  node_ip=$(kubectl get node "$node" -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}' \
    | tr ' ' '\n' | grep -m 1 -E '^[0-9]+\.')
  # expected name url
  kubectl -n "$NS" exec -i "$pod" -- sh -s -- "$node_ip" "$PI_IP" "$PG" <<'EOF' || fail=1
node_ip=$1 pi_ip=$2 pg=$3
fail=0
check() {
  expected=$1 name=$2 url=$3
  # time_connect stays 0 until the TCP handshake completes; PostgreSQL and
  # other non-HTTP ports connect and then time out on the HTTP request.
  connect=$(curl -ks -o /dev/null -w '%{time_connect}' --connect-timeout 4 -m 6 "$url" 2>/dev/null)
  rc=$?
  if [ "$rc" = 6 ]; then got=no-dns
  elif [ "$rc" = 28 ] && [ "${connect:-0}" = "0.000000" ]; then got=blocked
  else got=open
  fi
  if [ "$got" = "$expected" ]; then mark=ok; else mark=FAIL; fail=1; fi
  printf '%-4s %-8s %-38s (curl %s)\n' "$mark" "$got" "$name" "$rc"
}
if nslookup -timeout=3 kubernetes.default.svc.cluster.local >/dev/null 2>&1; then
  echo "ok   open     DNS (CoreDNS)"
else
  echo "FAIL blocked  DNS (CoreDNS)"; fail=1
fi
check open    "internet (github.com)"               https://github.com
check open    "Kubernetes API"                      https://kubernetes.default.svc
check open    "Traefik on homelab (hostPort 443)"   https://10.0.0.150
check open    "AdGuard on homelab (host network)"   http://10.0.0.150:53
check "$pg"   "PostgreSQL (postgres-rw)"            http://postgres-rw.postgresql.svc:5432
check blocked "Jenkins (namespace without label)"   http://jenkins.jenkins.svc:8080
check blocked "Talos apid on this node"             https://$node_ip:50000
check blocked "Talos apid on homelab"               https://10.0.0.150:50000
check blocked "kubelet on this node"                https://$node_ip:10250
if [ -n "$pi_ip" ]; then
  check blocked "LAN host (Raspberry Pi, DNS)"      http://$pi_ip:53
fi
check blocked "openbao"                             http://openbao-active.openbao.svc:8200/v1/sys/health
check blocked "immich"                              http://immich-server.immich.svc:2283
check blocked "nextcloud"                           http://nextcloud.nextcloud.svc:8080
check blocked "mail (mailu-admin)"                  http://mailu-admin.mail.svc:8080
check blocked "frigate"                             http://frigate.frigate.svc:8971
check blocked "SeaweedFS S3 on TrueNAS"             http://10.0.0.203:8333
check blocked "TrueNAS 10.0.0.203"                  https://10.0.0.203
check blocked "camera DNAT on the Cudy :8554"       http://10.0.0.224:8554
check blocked "claude-browser MCP (box only)"       http://claude-browser.claude-code.svc:8931
check blocked "codex-browser MCP (box only)"        http://codex-browser.codex.svc:8931
check blocked "antigravity-browser MCP (box only)"  http://antigravity-browser.antigravity.svc:8931
check blocked "t3-code-browser MCP (box only)"      http://t3-code-browser.t3-code.svc:8931
exit $fail
EOF
  kubectl -n "$NS" delete pod "$pod" --wait=false >/dev/null
done
exit $fail
