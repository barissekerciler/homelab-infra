# claude-agents

The Claude Code box's sandbox (apps/production/claude-code). The box is admin
here, within the limits in `limits.yaml`: every container's memory request
equals its limit, and the quota caps requested memory (14Gi), pods (40),
PersistentVolumeClaims (10) and their requested storage (200Gi). The
ConfigMap `box-job` (`job-configmap.yaml`) names the image the box's `job.sh`
starts its pods from; image automation keeps it on the newest uv release.
Guards:
- Baseline Pod Security: no privileged pods, hostPath or host network.
- `admission.yaml`, for every user:
  - no NFS or iSCSI volumes;
  - pods set no `priorityClassName` or `homelab-batch`, so nothing here
    evicts a workload outside the namespace.
- `admission.yaml`, for the claude-code and claude-agents ServiceAccounts:
  - no changes to NetworkPolicies or Ingresses;
  - no Flux, External Secrets or cert-manager objects: their controllers
    would apply them with cluster-wide rights;
  - Services only as ClusterIP, without externalIPs, so nothing here opens a
    port on the nodes.
- The ClusterSecretStore `openbao` does not serve this namespace or
  claude-code.
- The egress NetworkPolicies, which are allow lists. `claude-agents-egress`
  has the box's own rules: the internet without any private address range,
  the nodes on the ports of the Kubernetes API, AdGuard and Traefik, cluster
  DNS and the pods of namespaces labelled
  `home.bariss.dev/claude-box-client: "true"`. It selects every pod except
  the browser, which `claude-browser-egress` selects; a pod carries the label
  `app: claude-browser` or it does not, so one of the two always applies.
  Cilium enforces them (`talos/README.md`);
  `scripts/check-network-policies.sh` proves the first with a throwaway pod
  here on each node.

## claude-browser

The box's browser, in its own pod so a page that breaks Chromium lands
somewhere without the box's Claude, GitHub and cluster tokens.

- Xvfb screen `:99` with headed Chromium, driven by `@playwright/mcp` on 8931
  (streamable HTTP at `/mcp`). The box adds it as the `playwright` MCP server.
  The `vision` capability adds coordinate clicks on screenshots: computer use
  for the browser. Claude Code's own computer use is macOS only.
- Chromium runs as root without its sandbox. The node blocks the unprivileged
  user namespaces the sandbox needs, so the pod (no ServiceAccount token, no
  Secrets, its own egress policy) is the sandbox.
- Egress (`claude-browser-egress`): the internet, cluster DNS and the home
  hosts behind Traefik. No Kubernetes API, no AdGuard and no other namespace,
  so the browser cannot open a Service in claude-agents either.
- `/data` is the iSCSI claim `claude-browser-data`: the profile with site
  logins, the Playwright Chromium build, apt downloads and screenshots.
- Only the box reaches 8931. noVNC on 6080 is reachable only from Traefik:
  https://agent-browser.home.bariss.dev/vnc.html (LAN and Tailscale), behind
  the GitHub sign-in. Use it to watch or to sign in to sites by hand.
- The sign-in cookie is valid for every home host, and the box can read
  whatever reaches a pod behind the Service. The Ingress therefore runs a
  second middleware after the sign-in check, `claude-browser-strip-cookie`,
  which removes the `Cookie` header before the request is forwarded. noVNC
  uses no cookies.
