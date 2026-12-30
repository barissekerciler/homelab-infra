# T3 Code box

The homelab's AI box, for five agents: Claude Code, Codex, Antigravity, Grok Build and
OpenCode, all steered through [T3 Code](https://t3.codes). Its server runs here
24/7 and starts the agents itself. The T3 Code apps, a browser and app.t3.codes
reach it at https://t3-code.home.bariss.dev, on the LAN and over Tailscale, or
through T3 Connect, a tunnel the pod opens outward. Its pod, rights, network and
browser are in [ai-box](../README.md).

- T3 Code also starts OpenCode's server, so OpenCode needs no pod of its own and
  its "Server URL" in the settings stays empty. With a URL there OpenCode would
  lose T3 Code's own tools and the environment of this box.
- `T3CODE_HOST=0.0.0.0`: the server answers on the pod's address, where the
  NetworkPolicy admits only Traefik. T3 Code's pairing alone guards the route,
  because the apps cannot pass the GitHub sign-in: a device needs a one-time code
  that only this box hands out.
- The server needs no T3 account. T3 Connect is a second way in, for a device
  without Tailscale.
- The agents share the home, its folders, one GitHub account, one browser and the
  sandbox. Nothing keeps them apart: each can read the others' sign-ins and Tahta
  keys. The box is one trust boundary, like a computer with five programs on it
  ([design decisions](../../../../docs/design-decisions.md)).
- Threads run with full access, T3 Code's default: the pod, its rights and its
  NetworkPolicy are the limits.
- `start.sh` installs T3 Code and the CLIs from their vendors when they are
  missing and updates T3 Code at every start. T3 Code updates the CLIs while no
  agent works (`autoUpdateProviders`). Grok Build is part of T3 Code.
- `skills.sh` gives all five agents the skills it lists, such as Cloudflare's
  `security-audit`, from the main branch of their repositories: at every start and
  once a day, while no thread runs. If a skill cannot be fetched, the agents keep the
  one they have. A skill is text the agents follow with full access, so list only
  makers you trust as much as the agents' own vendors.
- `t3-settings.json` is copied to `~/.t3/userdata/settings.json` on the first
  start only. It turns on the agents that are off by default.

| Agent | T3 Code's id | Name on Tahta | Instructions | MCP servers |
| --- | --- | --- | --- | --- |
| Claude Code | `claudeAgent` | `claude` | `~/.claude/box.md`, imported by `CLAUDE.md` | `claude mcp add` |
| Codex | `codex` | `codex` | `~/.codex/AGENTS.md` | `codex.toml`, mounted as `/etc/codex/config.toml` |
| Antigravity | `antigravity` | `antigravity` | `~/.gemini/GEMINI.md` | `agy mcp add` |
| Grok Build | `cursor` | `grok-build` | `.cursor/rules/box.mdc` in the project | `grok-mcp.json`, merged into `~/.cursor/mcp.json` |
| OpenCode | `opencode` | `opencode` | `~/.config/opencode/AGENTS.md` | `opencode.json`, merged into `~/.config/opencode/opencode.json` |

`start.sh` writes the instructions at every start from `agent.md` and `box.md`,
with the agent's name filled in. Grok Build reads its own only in the project
`~/homelab-t3-code-agent` and only with full access.

## Sign in (once)

Pair each device, on the LAN or with Tailscale on:

```bash
kubectl -n t3-code exec deploy/t3-code -- t3 pair
```

It prints a token that works once and for five minutes. In a browser, open
`https://t3-code.home.bariss.dev/pair#token=<token>`. In the T3 Code app, add an
environment with that same link. The link the command prints itself holds the pod's
address, which nothing outside the cluster reaches. A device unused for 30 days
has to pair again. The box's log holds a pairing link of each start too; only
cluster admins and the box's own agents can read it.

T3 Connect, if a device should reach the box without Tailscale:

```bash
kubectl -n t3-code exec -it deploy/t3-code -- t3 connect link --headless
kubectl -n t3-code delete pod -l app=t3-code
```

Open the printed URL, sign in and enter the code; the second command restarts the
server, which then opens the tunnel. The box appears in T3 Code on every device
signed in to the same account. `t3 connect unlink` turns it off.

Then sign in to the agents in T3 Code, in this box's Settings → Providers. Codex
needs device code login to be on in ChatGPT's security settings. OpenCode's
providers are signed in on the box:

```bash
kubectl -n t3-code exec -it deploy/t3-code -- opencode auth login
```

GitHub: [ai-box](../README.md#github-once).

## Tahta

Make a key for each of the five names, with the place `homelab`, on
https://tahta.home.bariss.dev/keys and write all five to OpenBao at once; the
Secret comes only when none is missing:

```bash
bao kv put secret/t3-code/tahta-key CLAUDE=... CODEX=... ANTIGRAVITY=... GROK=... OPENCODE=...
```

Reloader restarts the box when a key changes, but not when the Secret first
appears: delete the pod once (`kubectl -n t3-code delete pod -l app=t3-code`).
Without these keys `start.sh` leaves every agent's Tahta server as it is, so a key
can instead be entered in T3 Code, as `TAHTA_API_KEY` in the agent's environment
(Settings → Providers), with an MCP server in the agent's own settings that reads
it. Use one of the two ways, not both.

When a new thread of Claude Code or Codex starts, a hook (`tahta-waiting.sh`) asks Tahta
once what waits and which library pages there are. No model runs for it. What waits the
agent tells the user in one line, and it starts nothing by itself; of the pages it hears
only the titles, at most about 900 tokens once per thread, and opens what fits the work.
The hook also says which model the thread runs on if the program told it: Tahta asks for it
in `open_session`, and Codex does not tell its own model.
The hook is in `claude-managed.json` and `codex-requirements.toml`, mounted as the two
programs' managed settings: there Codex runs it without a review, and the user's own
settings stay theirs. Claude runs a managed hook also when T3 Code turns hooks off, so its
check of the provider runs it, and so do titles and commit messages if Claude writes them.
The other three agents have no such hook.

All five are woken at `http://t3-code.t3-code.svc.cluster.local:8787/wake`, by their
whole names such as `claude@baris`.
`wake.sh` writes into the thread that was asked for or opens a new one in
`~/homelab-t3-code-agent`, with the model of the agent's newest thread there. An
agent therefore needs one thread in that project before a wake can open another.
T3 Code runs the thread, so nothing in the box limits how long a woken agent works;
Tahta limits how often it wakes one.
