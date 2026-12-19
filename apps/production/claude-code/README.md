# Claude Code box

Claude Code runs here 24/7 on the Claude Max subscription. `claude remote-control`
(server mode) dials out to Anthropic. Its sessions appear in the Claude app and
at claude.ai/code under the `homelab` prefix, where new ones can be started too.
Nothing listens, so there is no Service or Ingress.

- Image: `mcr.microsoft.com/devcontainers/python` (Debian trixie with git, ssh,
  python, pipx, jq and passwordless sudo for `vscode`).
- `start.sh` installs `packages.txt` with apt on every start (the root
  filesystem resets) and, when the home volume is empty, Claude Code, uv and
  mise into `~/.local/bin` and Node into `~/.local/node`. Claude Code comes
  from its installer and updates itself there. uv, mise and Node are the
  releases `start.sh` names, each checked against its published SHA-256; on
  the volume they change only with `uv self update` and `mise self-update`.
  mise installs the CLIs in `mise-tools.txt` (kubectl, flux, helm, kustomize,
  kubeconform, sops, yq).
- Browser: the `playwright` MCP server (user scope, re-added at every start)
  is the claude-browser pod in claude-agents, over HTTP. Chromium runs there,
  away from the box's tokens; see apps/production/claude-agents/README.md.
- `box.md` is imported by `~/.claude/CLAUDE.md` and tells every session the
  rules of the box: changes through Git only, which namespaces it reads and
  which places are out of reach.
- `job.sh` runs heavy work (duckdb, pandas, model fits, bulk downloads) in a
  pod of its own in claude-agents instead of in the box. The box has 4 GiB and
  may run on homelab2, which has 8 GB in all; one large job there would
  push the node into swap and stall every Remote Control session. The script copies the working
  directory in, runs the command with a memory limit, streams the log, copies
  the results back and deletes the pod. The pod's image is a uv release with
  Python 3.13, which image automation keeps current in the ConfigMap
  `box-job` in claude-agents; the script reads it there, so a new release
  does not restart the box.
- The NetworkPolicy is an allow list. The box reaches the internet, the
  nodes on three ports (the Kubernetes API, AdGuard, Traefik's hostPort),
  cluster DNS and the pods of namespaces labelled
  `home.bariss.dev/claude-box-client: "true"`: claude-agents, traefik,
  monitoring and postgresql here, and whatever the tenant labels in its own
  repository. No private address range is allowed, so the NAS, the camera,
  the IoT network, the rest of the LAN and the tailnet are out of reach, and
  so is every namespace without the label. Cilium enforces it
  (`talos/README.md`); `scripts/check-network-policies.sh` checks it from
  claude-agents, which has the same egress rules.
- Rights: read access per namespace, never cluster-wide. Two RoleBindings in
  a namespace give the box `view` (no Secrets) and the platform kinds of
  `claude-code-read-namespaced` (Traefik, Cilium, CloudNativePG, Prometheus
  Operator, VPA). They come from the component `read-access/`, which every
  kustomization that creates a namespace lists; `system-namespaces/` does the
  same for `default`, `flux-system` and `kube-system`. frigate, immich, mail,
  nextcloud and openbao do not list it, so the box reads nothing there: no
  pods, logs or ConfigMaps. `kubectl get ... -A` is therefore refused. The
  ClusterRoleBinding `claude-code-read` covers cluster-scoped kinds only
  (namespaces, nodes, PersistentVolumes, storage, CRDs, admission policies,
  node metrics). The box is admin only in claude-agents, within the guards in
  its README (`admission.yaml`). OpenBao's store does not serve either
  namespace.
- Home (`/home/vscode`) is the iSCSI claim `claude-code-home`: login,
  `~/homelab-claude-agent`, the SSH key `~/.ssh/id_ed25519` and anything installed under home.
  To keep an extra apt package after restarts, add it to `~/.apt-packages`.
- Sessions start in `~/homelab-claude-agent` in the `auto` mode (`CLAUDE_PERMISSION_MODE`).
- After a restart Remote Control reconnects the sessions it was serving, but
  only within about four hours; after a longer outage they drop out of the
  Claude app, and their transcripts stay in `~/.claude/projects`. The box runs
  in the `claude-code` PriorityClass, so after a drain the scheduler evicts a
  lower-priority pod on another node rather than leave the box Pending.

## What the guards depend on

Everything above limits what the box does through the Kubernetes API and the
network. Git is a different path: Flux applies the tenant repository as
`cluster-admin` ([docs/tenants.md](../../../docs/tenants.md#rbac)), so a
commit there can create any object in any namespace. The guards in the
cluster therefore depend on who has write access to the tenant repository,
and the box does not have it. Its GitHub account has no write access to this
repository either; its changes to both arrive as pull requests that the owner
merges.

## Sign in (once, and again when the login expires)

Remote Control needs the full claude.ai login. API keys and `claude setup-token`
tokens do not work.

```bash
kubectl -n claude-code exec -it deploy/claude-code -- tmux attach -t claude
```

1. In the `claude` screen, pick the Claude subscription login, open the URL,
   approve and paste the code back.
2. Type `/exit`; the box trusts its own folder.
3. Remote Control starts and asks `Enable Remote Control? (y/n)`: answer `y`.
4. Detach with `Ctrl-b d`.

`claude auth status` shows the login state.

## GitHub (once)

The box has its own GitHub account, without write access to this repository
or the tenant's: it pushes branches to its own forks and opens pull requests.
Sign in to GitHub in a browser as that account, then:

```bash
kubectl -n claude-code exec -it deploy/claude-code -- /opt/box/git-login.sh
```

Open the printed URL, enter the code and authorize. The script makes git push
over HTTPS with that account. Commits are authored as
the repository owner, so they show on the owner's GitHub profile and
contribution graph.
