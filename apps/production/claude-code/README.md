# Claude Code box

Claude Code runs here 24/7 on the Claude Max subscription. `claude remote-control`
(server mode) dials out to Anthropic. Its sessions appear in the Claude app and
at claude.ai/code under the `homelab` prefix, where new ones can be started too.
Only Tahta's webhook listens on the box; the other Service and the Ingress in
this namespace belong to its browser ([claude-browser](#claude-browser)).

- Image: `mcr.microsoft.com/devcontainers/python` (Debian trixie with git, ssh,
  python, pipx, jq and passwordless sudo for `vscode`).
- `start.sh` installs `packages.txt` with apt on every start (the root
  filesystem resets) and, when the home volume is empty, Claude Code, uv and
  mise into `~/.local/bin` and Node into `~/.local/node`. Claude Code comes
  from its installer and updates itself there. uv, mise and Node are the
  releases `start.sh` names. Each download is checked against a SHA-256
  that comes from the same origin as the file, which catches a broken
  download but not a compromised origin, and the `mise.run` script itself is
  not pinned. On the volume they change only with `uv self update` and
  `mise self-update`. mise installs the CLIs in `mise-tools.txt` (kubectl,
  flux, helm, kustomize, kubeconform, sops, yq); they follow the version
  prefix written there and are resolved and fetched again at every start.
- Browser: the `playwright` MCP server (user scope, re-added at every start)
  is the claude-browser pod beside the box, over HTTP. Chromium runs there,
  away from the box's tokens ([claude-browser](#claude-browser)).
- Mailbox: the `tahta` MCP server, added the same way, is shared with the
  Codex box and the Grok bot ([tahta](../tahta/README.md)).
- Waking: `wake.mjs` listens on port 8787 for Tahta's webhook, checks its
  signature against `TAHTA_PUBLIC_KEY` and runs `wake.sh`, which continues the
  session that was asked for with `claude -p`, as a copy if the session is still
  open, or starts a new one. It ends after its answer, at the latest after 30
  minutes, and at most two run at once. The NetworkPolicy admits only Tahta.
- `box.md` is imported by `~/.claude/CLAUDE.md` and tells every session the
  rules of the box: changes through Git only, which namespaces it reads and
  which places are out of reach.
- `job.sh` runs heavy work (duckdb, pandas, model fits, bulk downloads) in a
  pod of its own in claude-agents instead of in the box. The box has 4 GiB and
  may run on homelab2, which has 8 GB in all; one large job there would
  push the node into swap and stall every Remote Control session. The script copies the working
  directory in, runs the command with memory and disk limits, streams the
  log, copies the results back and deletes the pod. `.git` and `.claude` go
  neither way: the job pod does not see them, and code there cannot plant
  git hooks, git config or Claude settings beside the box's credentials. The pod's image is a uv release with
  Python 3.13, which image automation keeps current in the ConfigMap
  `box-job` in claude-agents; the script reads it there, so a new release
  does not restart the box.
- The NetworkPolicy is an allow list. The box reaches the internet, the
  nodes on three ports (the Kubernetes API, AdGuard, Traefik's hostPort),
  cluster DNS, the browser pod's MCP port and the pods of namespaces labelled
  `home.bariss.dev/claude-box-client: "true"`: claude-agents, traefik,
  monitoring, postgresql and tahta here, and whatever the tenant labels in its own
  repository. No private address range is allowed, so the NAS, the camera,
  the IoT network, the rest of the LAN and the tailnet are out of reach, and
  so are the pods of every namespace without the label, frigate, immich,
  mail, nextcloud and openbao among them. Their routes on Traefik are not:
  the box reaches every home host (login pages, share links), the mail ports
  Traefik serves and the PostgreSQL port in `postgresql`. Only logins and
  passwords stand between the box and the apps behind them. Cilium enforces it
  (`talos/README.md`); `scripts/check-network-policies.sh` checks it from
  claude-agents, which has the same egress rules apart from the browser's.
- Rights: read access per namespace, never cluster-wide. Two RoleBindings in
  a namespace give the box `view` (no Secrets) and the platform kinds of
  `claude-code-read-namespaced` (Traefik, Cilium, CloudNativePG, Prometheus
  Operator, VPA). They come from the component `read-access/`, which every
  kustomization that creates a namespace lists; `system-namespaces/` does the
  same for `default`, `flux-system` and `kube-system`. frigate, immich, mail,
  nextcloud, openbao and tahta do not list it, and neither do the
  [Codex box](../codex/README.md)'s codex and codex-agents or
  [grok-bot](../grok-bot/README.md), so the box reads no objects there
  through the API: no pods, logs or ConfigMaps. It still learns about them:
  Prometheus gives their pod names, images, restarts, claims and usage, and
  the PersistentVolumes' `claimRef`s and the nodes' image lists name them.
  `kubectl get ... -A` is refused. The
  ClusterRoleBinding `claude-code-read` covers cluster-scoped kinds only
  (namespaces, nodes, PersistentVolumes, storage, CRDs, admission policies,
  node metrics). The box is admin only in claude-agents, within the guards in
  its README (`admission.yaml`); OpenBao's store does not serve that
  namespace. In its own namespace the box has one right beyond reading: the
  Role `claude-code-delete-pods`, with which it restarts a stuck browser. It
  reads no Secrets here, runs nothing in another pod (no exec) and changes
  no Deployment.
- Prometheus: the box reads it in `monitoring` without a login, every series
  included: the cluster's, the NAS's and Home Assistant's. Prometheus runs
  with `--web.enable-lifecycle`, which its config reloader needs, so the box
  could also stop it through `/-/quit` (the pod restarts it) or reload its
  configuration. Both are accepted: the box follows the cluster through
  those metrics.
- Home (`/home/vscode`) is the iSCSI claim `claude-code-home`: login,
  `~/homelab-claude-agent`, the SSH key `~/.ssh/id_ed25519` and anything installed under home.
  To keep an extra apt package after restarts, add it to `~/.apt-packages`.
- Sessions start in `~/homelab-claude-agent` in the `auto` mode (`CLAUDE_PERMISSION_MODE`).
- After a restart Remote Control reconnects the sessions it was serving, but
  only within about four hours; after a longer outage they drop out of the
  Claude app, and their transcripts stay in `~/.claude/projects`. The box runs
  in the `claude-code` PriorityClass, so after a drain the scheduler evicts a
  lower-priority pod on another node rather than leave the box Pending.

## claude-browser

The box's browser, in its own pod so a page that breaks Chromium lands
somewhere without the box's Claude, GitHub and cluster tokens.

- Xvfb screen `:99` with headed Chromium, driven by `@playwright/mcp` on 8931
  (streamable HTTP at `/mcp`). The box adds it as the `playwright` MCP server.
  The `vision` capability adds coordinate clicks on screenshots: computer use
  for the browser. Claude Code's own computer use is macOS only.
- Image: `ghcr.io/barissekerciler/claude-browser`, which Jenkins builds from
  `browser/Dockerfile` ([CI](../../../docs/gitops.md#ci)): Microsoft's
  Playwright MCP image (Node, `@playwright/mcp`, the Chromium build it
  drives, Xvfb, fonts) plus x11vnc, noVNC and websockify. The pod installs
  nothing when it starts.
- The package is private, and the pod pulls it with the Secret `ghcr-pull`
  (`ghcr-pull-secret.yaml`), whose token opens every private package of the
  account. That is why the browser runs here and not in claude-agents, where
  the box reads Secrets. Here the box reads the pod and its logs and may
  delete it (`kubectl -n claude-code delete pod -l app=claude-browser`).
- The pod runs as uid 1000 (`runAsNonRoot`) without capabilities or privilege
  escalation, under the runtime's default seccomp profile.
- Chromium still runs with `--no-sandbox`. Its own sandbox has to create user
  namespaces, and the default seccomp profile refuses that to a process
  without `CAP_SYS_ADMIN`; the pod keeps the profile. So a page that takes
  over a renderer is not held by Chromium. What holds it is the pod: an
  unprivileged user in a container with no ServiceAccount token, no mounted
  Secret and an egress policy of its own. It still reaches everything
  Chromium does: the profile with its site logins, and the internet.
- Egress (`claude-browser-egress`): the internet, cluster DNS, the nodes on
  443 (Traefik's hostPort, where the home hosts resolve) and every port of
  every Traefik pod. No Kubernetes API, no AdGuard, no other namespace and
  not the box's pod.
- `/data` is the iSCSI claim `claude-browser-data`: the profile with site
  logins, and screenshots. `fsGroup` hands the volume to the pod's group.
  The start script removes the lock a killed Chromium leaves in the profile,
  so a deleted pod comes back usable.
- Over the network only the box's pod reaches 8931, and only Traefik
  reaches noVNC on 6080: https://agent-browser.home.bariss.dev/vnc.html (LAN
  and Tailscale), behind the GitHub sign-in. Use it to watch or to sign in to
  sites by hand, with the agent's own accounts only ([GitHub](#github-once)). Inside the pod both also answer on loopback, which Chromium
  reaches. The MCP server accepts only the Host the box uses
  (`claude-browser.claude-code.svc.cluster.local:8931`), and websockify hands
  out the screen, whose VNC server has no password, only to a WebSocket with
  the screen host's Origin. Both checks stop web pages, whose requests carry
  their own site's Host and Origin, and Chromium already refuses public pages
  any request to loopback. Code that takes over a Chromium process sets its
  own headers and passes both; the pod is what holds it.
- The sign-in cookie is valid for every home host, and a page that takes over
  Chromium could read whatever reaches its pod. The Ingress therefore runs a
  second middleware after the sign-in check, `claude-browser-strip-cookie`,
  which removes the `Cookie` header before the request is forwarded. noVNC
  uses no cookies.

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
over HTTPS with that account. Commits are authored as the owner of this
repository, under the noreply address the script reads from the GitHub API,
so they show on the owner's GitHub profile and contribution graph.

Only accounts made for the agent are signed in on the box and in its
browser, never the owner's GitHub account. The owner's account can push to
both repositories, and Flux applies the tenant's as `cluster-admin`, so the
agent, which drives the box and the browser completely, would hold the
cluster and everything in Git. `git-login.sh` refuses an account that can
push to either repository (or cannot read them) and signs it out again;
`/opt/box/git-login.sh --check` runs that check against the account signed
in now. Nothing checks the browser: sign in there by hand only with the
agent's own accounts.
