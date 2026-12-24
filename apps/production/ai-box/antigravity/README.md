# Antigravity box

Google's Antigravity CLI (`agy`) runs here 24/7 on the Google account. Its Remote
Control dials out to Google, and the box is steered from
https://antigravity.google.com with the same account, as the instance that
`agy remote-control status` names. The mobile app is not offered in the EU. What it shares
with the other boxes is in [ai-box](../README.md).

- `start.sh` keeps `agy remote-control serve` running once the box is signed in.
  It is the command of the systemd service that `agy remote-control start`
  installs, and a pod has no systemd.
- `start.sh` sets the permissions in `~/.gemini/antigravity-cli/settings.json` to
  what Antigravity calls "Turbo", again at every start: a session runs every
  command without asking. The "Auto" preset needs Antigravity's terminal sandbox
  and with it user namespaces, which the pod does not get. The limits are the
  pod's rights, its NetworkPolicy and what its accounts may do.
- `agent.md` and `box.md` are written to `~/.gemini/GEMINI.md` at every start,
  the MCP servers to `~/.gemini/config/mcp_config.json`.
- `wake.sh` continues a conversation with `agy --conversation` or starts one.
- The box starts without `secret/antigravity/tahta-key`; then it has no mailbox.
- The browser's screen: https://antigravity-browser.home.bariss.dev/vnc.html

## Sign in (once, and again when the login expires)

```bash
kubectl -n antigravity exec -it deploy/antigravity -- agy login --no-browser
```

Open the printed URL, sign in with Google and paste the code back. Within half a
minute the box starts Remote Control (`kubectl -n antigravity logs deploy/antigravity`).

`agy login --status` shows the login state; a real request proves it:

```bash
kubectl -n antigravity exec deploy/antigravity -- agy -p "Reply with OK"
```
