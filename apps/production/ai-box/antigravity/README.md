# Antigravity box

Google's Antigravity CLI (`agy`) runs here 24/7 on the Google account. Its hub
dials out to Google, and the box is steered from https://antigravity.google.com
with the same account. The mobile app is not offered in the EU. What it shares
with the other boxes is in [ai-box](../README.md).

- `start.sh` keeps `agy --hub --remote-control` running once the box is signed
  in. The CLI's own background service (`agy remote-control start`) needs
  systemd, which a pod does not have. The hub prints an address with a sign-in
  token; the script removes the token from the log.
- Permissions are chosen on the web page (Settings > Permissions) and stay on
  the home volume. "Turbo" runs every command without asking; the mode that
  relies on Antigravity's terminal sandbox does not work, because that needs
  user namespaces, which the pod does not get. The limits are the pod's rights,
  its NetworkPolicy and what its accounts may do.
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
minute the box starts the hub (`kubectl -n antigravity logs deploy/antigravity`).

`agy login --status` shows the login state; a real request proves it:

```bash
kubectl -n antigravity exec deploy/antigravity -- agy -p "Reply with OK"
```
