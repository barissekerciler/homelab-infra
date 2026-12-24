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
  command without asking, and Antigravity's own terminal sandbox stays off. The
  limits are the pod's rights, its NetworkPolicy and what its accounts may do.
- `agent.md` and `box.md` are written to `~/.gemini/GEMINI.md` at every start,
  the MCP servers to `~/.gemini/config/mcp_config.json`.
- `wake.sh` continues a conversation with `agy --conversation` or starts one.
- The box starts without `secret/antigravity/tahta-key`; then it has no mailbox.
  A new key reaches it when its pod is deleted ([below](#sandbox-and-gvisor)).
- The browser's screen: https://antigravity-browser.home.bariss.dev/vnc.html

## Sandbox and gVisor

The box is a `Sandbox` of
[Agent Sandbox](../../../../infrastructure/agent-sandbox/README.md):
`kustomization.yaml` turns the base's Deployment into one. The controller runs
it as one pod that is always called `antigravity`. That pod and the browser's run
under gVisor, so their system calls go to a kernel in user space and not to the
node's.

- **A change in Git does not restart the box.** The controller reads the image,
  the variables and the limits only when it creates the pod, and Reloader does not
  know the kind. Deleting the pod applies them, and the box may do that itself:

  ```bash
  kubectl -n antigravity delete pod antigravity
  ```

- `failedPodPolicy: Recreate` replaces a failed pod; the default leaves it there.
- The home is an ordinary claim the pod names, so it outlives the Sandbox.
- `operatingMode: Suspended` in the Sandbox's `spec` stops the pod and keeps the home.
- Goldilocks makes no VPA for a Sandbox: its requests are the base's.
- Prometheus and `kubectl top` show next to no memory for a container under
  gVisor. The pod's own series is right:
  `container_memory_working_set_bytes{namespace="antigravity",container=""}`.
- `kubectl port-forward` does not reach a pod under gVisor; `exec` and `logs` work.
- Grafana's alert `Antigravity box down` fires after 15 minutes without a ready
  pod.

## Sign in (once, and again when the login expires)

```bash
kubectl -n antigravity exec -it antigravity -- agy login --no-browser
```

Open the printed URL, sign in with Google and paste the code back. Within half a
minute the box starts Remote Control (`kubectl -n antigravity logs antigravity`).

`agy login --status` shows the login state; a real request proves it:

```bash
kubectl -n antigravity exec antigravity -- agy -p "Reply with OK"
```
