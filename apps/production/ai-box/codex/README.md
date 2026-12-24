# Codex box

OpenAI's Codex CLI runs here 24/7 on the ChatGPT subscription.
`codex remote-control` dials out to OpenAI, and the box appears in the ChatGPT
mobile app as the host `homelab-codex-agent`. What it shares with the other
boxes is in [ai-box](../README.md).

OpenAI documents Remote Control for hosts that run its desktop app on macOS
or Windows. On Linux the CLI's `codex remote-control` is marked experimental;
this box relies on it.

- `start.sh` keeps Codex's background server running (`codex remote-control
  start`), which `codex remote-control pair` talks to. The loop starts it once
  the box is signed in and again whenever it is gone.
- `config.toml` is mounted as `/etc/codex/config.toml`, Codex's system-wide
  settings; `~/.codex/config.toml` on the home volume overrides them.
  - `sandbox_mode = "danger-full-access"` and `approval_policy = "never"`:
    Codex's own sandbox (bubblewrap) has to create user namespaces, which the
    runtime's default seccomp profile refuses, so the pod is the sandbox. A
    session runs every command without asking; the limits are the pod's
    rights, its NetworkPolicy and what its accounts may do.
  - `features.apps = false`: ChatGPT's apps (connectors) are off by default.
    That is a default, not a guard: the box holds the full ChatGPT sign-in.
  - The MCP servers, and `~/homelab-codex-agent`, where sessions work, as a
    trusted project.
- `agent.md` and `box.md` are written to `~/.codex/AGENTS.md` at every start
  (Codex imports no file into its instructions).
- `wake.sh` hands the prompt to the session with `codex queue --resume` or
  starts one with `codex exec`.
- The browser's screen: https://codex-browser.home.bariss.dev/vnc.html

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
