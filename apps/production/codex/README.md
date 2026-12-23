# Codex box

OpenAI's Codex CLI runs here 24/7 on the ChatGPT subscription: the
[Claude Code box](../claude-code/README.md) under other names, with its own
home, browser and sandbox ([codex-agents](../codex-agents/README.md)).
`codex remote-control` dials out to OpenAI, and the box appears in the ChatGPT
mobile app as the host `homelab-codex-agent`. Only Tahta's webhook listens on the box; the
other Service and the Ingress in this namespace belong to its browser
([codex-browser](#codex-browser)).

OpenAI documents Remote Control for hosts that run its desktop app on macOS
or Windows. On Linux the CLI's `codex remote-control` is marked experimental;
this box relies on it.

- Image: `mcr.microsoft.com/devcontainers/python` (Debian trixie with git, ssh,
  python, pipx, jq and passwordless sudo for `vscode`).
- `start.sh` installs `packages.txt` with apt on every start (the root
  filesystem resets) and, when the home volume is empty, Codex, uv and mise
  into `~/.local/bin` and Node into `~/.local/node`. Codex comes from its
  installer (`chatgpt.com/codex/install.sh`) into `~/.codex/packages` and
  updates itself there. uv, mise, Node and the CLIs in `mise-tools.txt` are
  pinned and checked as on the Claude Code box.
- `start.sh` then keeps Remote Control running: Codex's background server
  (`codex remote-control start`), which `codex remote-control pair` talks to.
  The loop starts it once the box is signed in and again whenever it is gone.
- `config.toml` is mounted as `/etc/codex/config.toml`, Codex's system-wide
  settings; `~/.codex/config.toml` on the home volume overrides them.
  - `sandbox_mode = "danger-full-access"` and `approval_policy = "never"`:
    Codex's own sandbox (bubblewrap) has to create user namespaces, which the
    runtime's default seccomp profile refuses, so the pod is the sandbox. A
    session runs every command without asking; the limits are the pod's
    rights, its NetworkPolicy and what its accounts may do.
  - `features.apps = false`: ChatGPT's apps (connectors) are off by default.
    That is a default, not a guard: the box holds the full ChatGPT sign-in.
  - The `playwright` MCP server is the codex-browser pod, over HTTP.
  - The `tahta` MCP server is the mailbox shared with the Claude Code box
    and the Grok bot ([tahta](../tahta/README.md)).
- Waking: `wake.mjs`, the same file as the Claude Code box's, receives Tahta's
  webhook on port 8787, and `wake.sh` hands the prompt to the session with
  `codex queue --resume` or starts one with `codex exec`.
  - `~/homelab-codex-agent`, where sessions work, is a trusted project.
- `box.md` is copied to `~/.codex/AGENTS.md` at every start (Codex imports no
  file into its instructions) and tells every session the rules of the box:
  changes through Git only, which namespaces it reads and which places are
  out of reach.
- `job.sh` runs heavy work in a pod of its own in codex-agents instead of in
  the box, which has 4 GiB. It copies the working directory in, runs the
  command with memory and disk limits, streams the log, copies the results
  back and deletes the pod. `.git` and `.codex` go neither way. The pod's
  image is the uv release in the ConfigMap `box-job` in codex-agents, which
  image automation keeps current.
- The NetworkPolicy is an allow list. The box reaches the internet, the
  nodes on three ports (the Kubernetes API, AdGuard, Traefik's hostPort),
  cluster DNS, the browser pod's MCP port and the pods of namespaces labelled
  `home.bariss.dev/codex-box-client: "true"`: codex-agents, traefik,
  monitoring, postgresql and tahta here, and whatever the tenant labels in its own
  repository. No private address range is allowed, so the NAS, the camera,
  the IoT network, the rest of the LAN and the tailnet are out of reach, and
  so are the pods of every namespace without the label, frigate, immich,
  mail, nextcloud, openbao and the Claude Code box's two among them. Their
  routes on Traefik are not: the box reaches every home host (login pages,
  share links), the mail ports Traefik serves and the PostgreSQL port in
  `postgresql`. Only logins and passwords stand between the box and the apps
  behind them. `scripts/check-network-policies.sh codex-agents` checks it
  from the sandbox, which has the same egress rules apart from the browser's.
- Rights: read access per namespace, never cluster-wide. Two RoleBindings in
  a namespace give the box `view` (no Secrets) and the platform kinds of
  `codex-read-namespaced`. They come from the component `read-access/`,
  which every kustomization that creates a namespace lists beside the Claude
  Code box's; `../claude-code/system-namespaces/` does the same for
  `default`, `flux-system` and `kube-system`. frigate, immich, mail,
  nextcloud, openbao and tahta do not list it, and neither do claude-code and
  claude-agents (the two boxes read nothing of each other) or grok-bot. The
  ClusterRoleBinding `codex-read` covers cluster-scoped kinds only. The box
  is admin only in codex-agents, within the guards in its README; OpenBao's
  store does not serve that namespace. In its own namespace the box has one
  right beyond reading: the Role `codex-delete-pods`, with which it restarts
  a stuck browser.
- Prometheus: the box reads it in `monitoring` without a login, as the
  Claude Code box does.
- Home (`/home/vscode`) is the iSCSI claim `codex-home`: the sign-in
  (`~/.codex/auth.json`), sessions, `~/homelab-codex-agent`, the SSH key
  `~/.ssh/id_ed25519` and anything installed under home. To keep an extra apt
  package after restarts, add it to `~/.apt-packages`.
- The box runs in the `codex` PriorityClass, so after a drain the scheduler
  evicts a lower-priority pod on another node rather than leave it Pending.

## codex-browser

The box's browser, in its own pod so a page that breaks Chromium lands
somewhere without the box's ChatGPT, GitHub and cluster tokens. It is the
Claude Code box's browser pod under another name
([claude-browser](../claude-code/README.md#claude-browser)): the same image
(`ghcr.io/barissekerciler/claude-browser`, pulled with `ghcr-pull`), the same
unprivileged user, the same egress rules and checks on its two listeners.

- `/data` is the iSCSI claim `codex-browser-data`: its own profile with site
  logins, and screenshots.
- Over the network only the box's pod reaches the MCP port 8931, and only
  Traefik reaches noVNC on 6080: https://codex-browser.home.bariss.dev/vnc.html
  (LAN and Tailscale), behind the GitHub sign-in. Use it to watch or to sign
  in to sites by hand, with the agent's own accounts only.

## What the guards depend on

As for the Claude Code box
([what the guards depend on](../claude-code/README.md#what-the-guards-depend-on)):
Flux applies the tenant repository as `cluster-admin`, so the guards hold as
long as the box's GitHub account cannot write to either repository. Its
changes arrive as pull requests that the owner merges.

## Sign in (once, and again when the login expires)

Remote Control needs the ChatGPT login, not an API key. Device code login has
to be on in ChatGPT's security settings.

```bash
kubectl -n codex exec -it deploy/codex -- codex login --device-auth
```

Open the printed URL, sign in and enter the code. Within half a minute the
box starts Remote Control (`kubectl -n codex logs deploy/codex`). Then pair
the phone:

```bash
kubectl -n codex exec deploy/codex -- codex remote-control pair
```

Enter the printed code in the ChatGPT mobile app, where it adds a host.

`codex login status` and the pod log do not notice a login that OpenAI has
revoked. A real request does:

```bash
kubectl -n codex exec deploy/codex -- codex exec --ephemeral --skip-git-repo-check "Reply with OK"
```

If it fails, sign in again, then run `codex remote-control stop` in the box;
its loop starts the server again with the new login.

## GitHub (once)

The box pushes to its own forks and opens pull requests, with an account
made for the agent that has no write access to this repository or the
tenant's. Sign in to GitHub in a browser as that account, then:

```bash
kubectl -n codex exec -it deploy/codex -- /opt/box/git-login.sh
```

The script is the Claude Code box's ([GitHub](../claude-code/README.md#github-once)):
it refuses an account that can push to either repository, and
`/opt/box/git-login.sh --check` runs that check against the account signed in
now. Never sign in here or in the browser with the owner's accounts.
