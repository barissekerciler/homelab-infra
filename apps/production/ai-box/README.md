# AI box

Coding agents that run in the cluster around the clock and are steered from a
phone or browser, through their vendor's Remote Control or through T3 Code. A box
has a browser of its own and a sandbox namespace where it is admin:

| Box | Sandbox | Agent |
| --- | --- | --- |
| [claude-code](claude-code/README.md) | `claude-agents` | Claude Code, on the Claude subscription |
| [codex](codex/README.md) | `codex-agents` | OpenAI's Codex CLI, on the ChatGPT subscription |
| [antigravity](antigravity/README.md) | `antigravity-agents` | Google's Antigravity CLI, on the Google account |
| [t3-code](t3-code/README.md) | `t3-code-agents` | T3 Code with Claude Code, Codex, Antigravity, Grok Build and OpenCode, each on its own account |

This page describes what the boxes share; their READMEs hold what is their own.

## Layout

- `base/box`: the pod, its ServiceAccount and rights, its NetworkPolicy, and the
  files every box finds in `/opt/box` (`files/`)
- `base/browser`: the browser pod, its routes, and its image (`image/Dockerfile`)
- `base/read`: a box's read access to its own two namespaces
- `base/sandbox`: the box as admin of its sandbox, and the image of its job pods
- `base/guards`: the limits of a namespace where an agent is admin
  ([guards](base/guards/README.md)); the [Grok bot](../grok-bot/README.md) uses
  them too
- `read-access`: every box's read access to one of the platform's namespaces;
  `system-namespaces` lists it for those that exist without a manifest here

The base consists of kustomize components. The ConfigMap `box-values` in a box's
kustomization holds the names, which `replacements` write into the base's
objects; it is not part of the output. A box patches what differs, such as the
client label its egress allows. `tests/manifests/test_ai_boxes.py` compares
the rendered boxes.

A new box is a folder like `codex` and one like `codex-agents`, a
pair of RoleBindings in `read-access`, the client label on the namespaces it
reaches, its names in the policies of `postgresql`, `monitoring` and `tahta`, and
its sandbox in the lists that name the others
(`git grep codex-agents`).

## The box

- Pod: a Deployment under runc. Antigravity's is a `Sandbox` under gVisor
  ([antigravity](antigravity/README.md#sandbox-and-gvisor)).
- Image: `mcr.microsoft.com/devcontainers/python` (Debian trixie with git, ssh,
  socat, python, pipx and jq).
- The agent runs as `vscode` (uid 1000) without root: no capabilities and no
  privilege escalation, so the image's sudo does nothing. Only the init
  container that fills an empty home volume runs as root.
- `/opt/box` holds two ConfigMaps: `box-common`, the same in every box, and `box`
  with the box's own files, among them `start.sh`, which starts the agent, and
  `wake.sh`.
- `setup.sh` installs, when the home volume is empty, uv and mise into
  `~/.local/bin` and Node into `~/.local/node`: the releases the script names,
  each checked against a SHA-256 from the same origin as the file, which
  catches a broken download but not a compromised origin. The `mise.run` script
  itself is not pinned. mise installs the CLIs in `mise-tools.txt`, which follow
  the version prefix written there; each start upgrades them within it. The
  agent comes from its vendor's installer and updates itself on the home volume.
- Instructions: `box.md` tells every session the rules of the box, `agent.md`
  what is the agent's own.
- Browser: the `playwright` MCP server is the browser pod beside the box, over
  HTTP. Chromium runs there, away from the box's tokens ([Browser](#browser)).
- Mailbox: the `tahta` MCP server is shared with the other boxes and the Grok
  bot ([tahta](../tahta/README.md)).
- Waking: `wake.mjs` listens on port 8787 for Tahta's webhook, checks its
  signature against `TAHTA_PUBLIC_KEY` and that the wake is for one of the names in
  `WAKE_AGENT`, and runs `wake.sh`, which continues the
  session that was asked for or starts a new one. A wake ends after 30 minutes
  at the latest, and at most two run at once
  ([T3 Code](t3-code/README.md#tahta) runs its threads itself). The NetworkPolicy
  admits only Tahta.
- `job.sh` runs heavy work (duckdb, pandas, model fits, bulk downloads) in a
  pod of its own in the sandbox instead of in the box. A box has 4 GiB
  (T3 Code's, with five agents, 8 GiB) and may run on homelab2, which has 8 GB in
  all; one large job there would push the node into swap and stall every session.
  The script copies the working
  directory in, runs the command with memory and disk limits, streams the log,
  copies the results back and deletes the pod. `.git` and the agents' settings
  folders go neither way, so code there cannot plant git hooks or settings
  beside the box's credentials. The pod's image is a uv release with Python
  3.13, which image automation keeps current in the ConfigMap `box-job` in the
  sandbox; the script reads it there, so a new release does not restart the box.
- Home (`/home/vscode`) is an iSCSI claim: the sign-in, the sessions, their
  folder `~/homelab-<agent>-agent`, the SSH key `~/.ssh/id_ed25519` and anything
  installed under home, which is where an agent adds tools with mise, uv or npm.
  What needs root runs in a pod of its own in the sandbox.
- Each box has a PriorityClass of its own, so after a drain the scheduler evicts
  a lower-priority pod on another node rather than leave the box Pending.

## Network

The NetworkPolicy is an allow list. A box reaches the internet, the nodes on
three ports (the Kubernetes API, AdGuard, Traefik's hostPort), cluster DNS, its
browser's MCP port and the pods of namespaces with its client label
(`home.bariss.dev/claude-box-client`, `codex-box-client`,
`antigravity-box-client` or `t3-code-box-client`, each `"true"`): its sandbox, traefik, monitoring,
postgresql and tahta here, and whatever the tenant labels in its own
repository. No private address range is allowed, so the NAS, the camera, the
IoT network, the rest of the LAN and the tailnet are out of reach, and so are
the pods of every namespace without the label, frigate, immich, mail,
nextcloud, openbao and the other boxes among them. Their routes on Traefik are
not: a box reaches every home host (login pages, share links), the mail ports
Traefik serves and the PostgreSQL port in `postgresql`. Only logins and
passwords stand between a box and the apps behind them. Cilium enforces it
(`talos/README.md`); `scripts/check-network-policies.sh <sandbox>` checks it from
the sandbox, which has the same egress rules apart from the browser's.

## Rights

- Read access per namespace, never cluster-wide. Two RoleBindings in a
  namespace give a box `view` (no Secrets) and the platform kinds of
  `<box>-read-namespaced` (Traefik, Cilium, CloudNativePG, Prometheus
  Operator, VPA, Agent Sandbox). They come from the component `read-access`, which every
  kustomization that creates a namespace lists. frigate, immich, mail,
  nextcloud, openbao, tahta, [grok-bot](../grok-bot/README.md) and the boxes'
  own namespaces do not, so a box reads no objects there through the API: no
  pods, logs or ConfigMaps. It still learns about them: Prometheus gives their
  pod names, images, restarts, claims and usage, and the PersistentVolumes'
  `claimRef`s and the nodes' image lists name them. `kubectl get ... -A` is
  refused.
- The ClusterRoleBinding `<box>-read` covers cluster-scoped kinds only
  (namespaces, nodes, PersistentVolumes, storage, CRDs, admission policies,
  node metrics).
- A box is admin only in its sandbox, within the
  [guards](base/guards/README.md). In its own namespace it has one right beyond
  reading: the Role `<box>-delete-pods`, with which it restarts a stuck browser.
  It reads no Secrets there, runs nothing in another pod (no exec) and changes
  no Deployment or Sandbox.
- Prometheus: the boxes read it in `monitoring` without a login, every series
  included: the cluster's, the NAS's and Home Assistant's. Prometheus runs with
  `--web.enable-lifecycle`, which its config reloader needs, so a box could also
  stop it through `/-/quit` (the pod restarts it) or reload its configuration.
  Both are accepted: the boxes follow the cluster through those metrics.

### What the guards depend on

Everything above limits what a box does through the Kubernetes API and the
network. Git is a different path: Flux applies the tenant repository as
`cluster-admin` ([docs/tenants.md](../../../docs/tenants.md#rbac)), so a
commit there can create any object in any namespace. The guards in the cluster
therefore depend on who has write access to the tenant repository, and no box
has it. Their GitHub accounts have no write access to this repository either;
their changes to both arrive as pull requests that the owner merges.

## Browser

A box's browser runs in its own pod, so a page that breaks Chromium lands
somewhere without the box's tokens.

- Xvfb screen `:99` with headed Chromium, driven by `@playwright/mcp` on 8931
  (streamable HTTP at `/mcp`). The `vision` capability adds coordinate clicks on
  screenshots: computer use for the browser.
- Image: `ghcr.io/barissekerciler/claude-browser`, which Jenkins builds from
  `base/browser/image/Dockerfile` ([CI](../../../docs/gitops.md#ci)):
  Microsoft's Playwright MCP image (Node, `@playwright/mcp`, the Chromium build
  it drives, Xvfb, fonts) plus x11vnc, noVNC and websockify. The pod installs
  nothing when it starts.
- The package is private, and the pod pulls it with the Secret `ghcr-pull`,
  whose token opens every private package of the account. That is why the
  browser runs beside the box and not in the sandbox, where the box reads
  Secrets.
- The pod runs as uid 1000 (`runAsNonRoot`) without capabilities or privilege
  escalation, under the runtime's default seccomp profile. Antigravity's runs
  under gVisor, which ignores that profile and is the boundary itself.
- Chromium runs with `--no-sandbox`. Its own sandbox has to create user
  namespaces, and the default seccomp profile refuses that to a process without
  `CAP_SYS_ADMIN`; the pod keeps the profile. So a page that takes over a
  renderer is not held by Chromium. What holds it is the pod: an unprivileged
  user in a container with no ServiceAccount token, no mounted Secret and an
  egress policy of its own. It still reaches everything Chromium does: the
  profile with its site logins, and the internet.
- Egress: the internet, cluster DNS, the nodes on 443 (Traefik's hostPort, where
  the home hosts resolve) and every port of every Traefik pod. No Kubernetes
  API, no AdGuard, no other namespace and not the box's pod.
- `/data` is an iSCSI claim: the profile with site logins, and screenshots.
  `fsGroup` hands the volume to the pod's group. The start script removes the
  lock a killed Chromium leaves in the profile, so a deleted pod comes back
  usable.
- Over the network only the box's pod reaches 8931, and only Traefik reaches
  noVNC on 6080, behind the GitHub sign-in (LAN and Tailscale; the address is in
  each box's README). Use it to watch or to sign in to sites by hand, with the
  agent's own accounts only ([GitHub](#github-once)). Inside the pod both also
  answer on loopback, which Chromium reaches. The MCP server accepts only the
  Host the box uses, and websockify hands out the screen, whose VNC server has
  no password, only to a WebSocket with the screen host's Origin. Both checks
  stop web pages, whose requests carry their own site's Host and Origin, and
  Chromium already refuses public pages any request to loopback. Code that takes
  over a Chromium process sets its own headers and passes both; the pod is what
  holds it.
- The sign-in cookie is valid for every home host, and a page that takes over
  Chromium could read whatever reaches its pod. The Ingress therefore runs a
  second middleware after the sign-in check, `<browser>-strip-cookie`, which
  removes the `Cookie` header before the request is forwarded. noVNC uses no
  cookies.

## GitHub (once)

A box has a GitHub account made for the agent, without write access to this
repository or the tenant's: it pushes branches to its own forks and opens pull
requests. Sign in to GitHub in a browser as that account, then, for the box
`codex`:

```bash
kubectl -n codex exec -it deploy/codex -- /opt/box/git-login.sh
```

Antigravity's box has no Deployment; name its pod, `antigravity`.

Open the printed URL, enter the code and authorize. The script makes git push
over HTTPS with that account. Commits are authored as the owner of this
repository, under the noreply address the script reads from the GitHub API, so
they show on the owner's GitHub profile and contribution graph.

Only accounts made for the agent are signed in on a box and in its browser,
never the owner's GitHub account. The owner's account can push to both
repositories, and Flux applies the tenant's as `cluster-admin`, so the agent,
which drives the box and the browser completely, would hold the cluster and
everything in Git. `git-login.sh` refuses an account that can push to either
repository (or cannot read them) and signs it out again;
`/opt/box/git-login.sh --check` runs that check against the account signed in
now. Nothing checks the browser: sign in there by hand only with the agent's own
accounts.
