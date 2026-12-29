# Docs

- [Architecture and GitOps](gitops.md): overview diagram and hosts, Flux and
  the order it applies things in, CRDs from charts, bootstrap, network, the
  GitHub sign-in for admin UIs, secrets, Helm, monitoring, image automation,
  CI, backups and disaster recovery.
- [Design decisions and trade-offs](design-decisions.md): what a review tends
  to flag, and why it is the way it is.
- [Tenants](tenants.md): how a private repository runs on the cluster as a
  Flux tenant.

Runbooks sit next to what they describe:

| Runbook | Covers |
| --- | --- |
| [Talos](../talos/README.md) | Machine configs, Cilium and the NetworkPolicies, reinstalling a node, Tailscale, upgrades |
| [PostgreSQL](../apps/production/postgresql/README.md) | The two CloudNativePG clusters, roles and passwords, failover, backups, restore |
| [OpenBao](../apps/production/openbao/README.md) | Adding secrets, keys kept outside the cluster, bootstrap, snapshots, restore |
| [Keycloak](../apps/production/keycloak/README.md) | The account server: first sign-in, people and roles, connecting an app, secrets, lost access |
| [SeaweedFS](../truenas/apps/seaweedfs/README.md) | The S3 staging area for backups on TrueNAS: buckets, keys, install, offsite copy |
| [node-exporter](../truenas/apps/node-exporter/README.md) | The NAS's metrics for Prometheus |
| [Mailu](../apps/production/mail/mailu/README.md) | The mail server: components, volumes, access, secrets |
| [Umami](../apps/production/umami/README.md) | Web analytics: the dashboard, the tracker on the blog, first sign-in, secrets |
| [WatchParty](../apps/production/watchparty/README.md) | Watching videos together: the image built from upstream, what is left out |
| [Frigate](../apps/production/frigate/README.md) | The camera, offsite recordings, restore after losing the house |
| [AI box](../apps/production/ai-box/README.md) | The 24/7 agent box: layout, network, rights, browser, GitHub |
| [T3 Code box](../apps/production/ai-box/t3-code/README.md) | T3 Code with five agents: pairing, T3 Connect, sign-in, Tahta keys |
| [Guards](../apps/production/ai-box/base/guards/README.md) | The limits of the box's sandbox and the Grok bot's namespace |
| [Agent Sandbox](../infrastructure/agent-sandbox/README.md) | The controller for one-pod agent sandboxes: how it updates, gVisor, removal |
| [Tahta](../apps/production/tahta/README.md) | The mailbox and library the agents share: access, API keys, the web pages, data |
| [codeview](../apps/production/codeview/README.md) | Pushes and pull requests as a change of the design: addresses, how a page is made, isolation |
| [grok-bot](../apps/production/grok-bot/README.md) | The Grok bot's namespace, its guards and its kubeconfig |
