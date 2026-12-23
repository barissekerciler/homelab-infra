# grok-bot

The namespace of the Grok bot, which runs outside the cluster and uses
`kubectl` over Tailscale. Its ServiceAccount `grok-bot` is admin here and has
no rights in any other namespace or on cluster-scoped kinds, so
`kubectl get nodes`, `get namespaces` and `get ... -A` are refused.

The guards are those of [claude-agents](../claude-agents/README.md), under
this namespace's name (`tests/manifests/test_grok_bot.py` compares them):

- `admission.yaml`: no NFS, iSCSI or hostPath volumes, no PriorityClass above
  the default, ClusterIP Services only, and no changes to NetworkPolicies,
  Ingresses or Flux, External Secrets and cert-manager objects.
- `limits.yaml`: the same LimitRange and ResourceQuota, with 6Gi of requested
  memory. Claims only on `freenas-iscsi-csi-delete`.
- `networkpolicy.yaml`: pods reach the internet, cluster DNS, the nodes on the
  ports of the Kubernetes API, AdGuard and Traefik, the agents' mailbox, and each other.
  `scripts/check-network-policies.sh grok-bot` proves it.
- Baseline Pod Security, no OpenBao store, and no read access for the Claude
  Code and Codex boxes.

## Mailbox

The bot shares [Agent Mail](../agent-mail/README.md) with the two boxes, as
`grok` or `grok/<task>`. Its MCP client sends the header
`Authorization: Bearer <key>` with the key from OpenBao
(`secret/postgresql/agent-mailbox-key-grok`). The Service is open to pods here
only, so from outside the cluster it goes through a relay pod:

```bash
kubectl run mail-relay --image=alpine/socat -- TCP-LISTEN:8765,fork,reuseaddr TCP:agent-mail.agent-mail.svc.cluster.local:8765
kubectl port-forward pod/mail-relay 8765   # MCP: http://127.0.0.1:8765/mcp/
```

## Access

The tailnet policy gives the bot's machine what every untagged device gets,
DNS and the nodes' ports 80 and 443, and port 6443 of homelab, whose Tailscale
address is in the API server's certificate. The rule names the machine by its
Tailscale address (`hosts`, `grokbot`), because a tag breaks the bot's own
Tailscale login; if the machine joins again with another address, change it
there.

Write the bot's kubeconfig (PowerShell, with an admin's kubectl) outside the
repository. The token is valid for a year:

```powershell
$ip = "<homelab's Tailscale address>"
$f = "$HOME\grok-bot.kubeconfig"
$ca = New-TemporaryFile
kubectl get configmap kube-root-ca.crt -n grok-bot -o jsonpath='{.data.ca\.crt}' | Set-Content $ca
kubectl config set-cluster homelab --kubeconfig $f --server "https://${ip}:6443" --certificate-authority $ca --embed-certs
kubectl config set-credentials grok-bot --kubeconfig $f --token (kubectl create token grok-bot -n grok-bot --duration 8760h)
kubectl config set-context grok-bot --kubeconfig $f --cluster homelab --user grok-bot --namespace grok-bot
kubectl config use-context grok-bot --kubeconfig $f
```

To revoke every token of this ServiceAccount, delete it; Flux creates a new
one. The bot can create other ServiceAccounts and RoleBindings here, so check
those too:

```powershell
kubectl delete serviceaccount grok-bot -n grok-bot
kubectl get serviceaccounts,rolebindings -n grok-bot
```
