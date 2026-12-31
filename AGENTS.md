# AGENTS.md

Guidance for coding agents (and humans) working in this repository.

## Overview

A GitOps-managed homelab. Flux reconciles the `main` branch into a four-node
Talos Linux cluster. Secret values live in OpenBao; Git holds ExternalSecrets
that the External Secrets Operator turns into Secrets. SOPS with Age is left
only for the democratic-csi driver configs, which OpenBao's own volume needs.
All deployment changes go through Git, not direct cluster commands.

This repository is public. Private apps live in a separate repository that the
cluster runs as a Flux tenant ([docs/tenants.md](docs/tenants.md)); never copy
anything from it into this one.

## Design decisions

The choices that shape this cluster, and what each one costs, are in
[docs/design-decisions.md](docs/design-decisions.md); how the pieces fit
together is in [docs/gitops.md](docs/gitops.md). Read both before changing one
of them.

## Layout

- `clusters/homelab/`: Flux bootstrap (`flux-system/`) and the cluster's Flux Kustomizations
- `infrastructure/`: core components, Helm chart sources and image automation
- `apps/`: applications: shared bases in `apps/base/`, environments in
  `apps/production/` and `apps/dev/`
- `components/`: Kustomize resources shared across applications and infrastructure
- `tenants/`: Flux tenants: namespace, ServiceAccount, Git source and
  Kustomizations for each private repository
- `talos/`: Talos machine config patches, applied with `talosctl`, not by Flux
  (`talos/README.md`). homelab (10.0.0.150), homelab2 (10.0.0.151) and
  homelab3 (10.0.0.152) are control planes that also run workloads; homelab4
  (10.0.0.153) is a worker the tenant reserves for one of its workloads with
  a NoSchedule taint (`dedicated`). Cilium (`infrastructure/cilium`) is the
  CNI, replaces kube-proxy and enforces NetworkPolicies (check:
  `scripts/check-network-policies.sh`). tuppr
  (`infrastructure/tuppr`) upgrades Talos and Kubernetes patch releases at
  night; Flux image automation bumps its target versions.
- `truenas/`: apps on the TrueNAS host (node-exporter, SeaweedFS), installed by hand
- `scripts/`: validation helpers
- `tests/`: pytest checks for the manifests
- `Jenkinsfile`: the checks Jenkins runs on every branch and pull request,
  from forks only those of the agents' account
  (`scripts/validate.sh`, the tests and a flate render of every Kustomization
  and HelmRelease) and, on `main`, the build of the AI box's browser
  image (`apps/production/ai-box/base/browser/image/Dockerfile`)
- `jenkins/library/`: the Jenkins library that Tahta's and codeview's
  Jenkinsfiles use: their pipeline and build pod, with the versions of BuildKit
  and skopeo. Jenkins runs `main`'s version for the next build of each
- `docs/`: [gitops.md](docs/gitops.md) (overview diagram and hosts,
  Kustomization order, bootstrap, network, secrets, Helm, monitoring, image
  automation, CI, backups and disaster recovery),
  [design-decisions.md](docs/design-decisions.md),
  [tenants.md](docs/tenants.md), and [README.md](docs/README.md), the index of
  these and of the runbooks beside the components

## Flux flow

Flux applies `main` through the Kustomizations in `clusters/homelab/`; their order
and what each one waits for are in [docs/gitops.md](docs/gitops.md#flux).

Helm applications use a `release.yaml` HelmRelease beside their resources
(the two CSI drivers patch a shared release in `democratic-csi/base`).
Values are inline and chart versions stay inside one major (`43.x`), so
minors and patches arrive by themselves and a new major is a manual edit
after reading its upgrade notes. A 0.x chart takes `0.N.x` or `0.x`, with a
comment above `version:` saying why
(`tests/manifests/test_helm_chart_ranges.py`).

## Key components

- `flux` with image automation (every image outside a chart's defaults
  follows its newest minor and patch); `flux-operator` only for its Flux
  metrics (`flux_resource_info`), without a FluxInstance or its Web UI
- `sign-in` (`apps/production/sign-in`): the sign-in with Keycloak in front of the
  admin UIs, one `oauth2-proxy` and one client per app from `apps/base/sign-in`. The
  shared one (`infrastructure/oauth2-proxy/home-bariss-dev`, `auth.home.bariss.dev`) is
  left for Mailu's admin page and the tenant's apps
- `keycloak`: the account server on `id.bariss.dev`, realm `homelab`; that sign-in is
  public, the admin console is on `id.home.bariss.dev`.
  Keycloak's own chart (`infrastructure/keycloak-operator`) installs the operator;
  server, realm and one client per app are objects in `apps/production/keycloak`,
  the database is in the main PostgreSQL cluster
- `jenkins`: CI, including this repository's checks and the AI
  box's browser image (`Jenkinsfile`), the tenant's job (`homelab-private`),
  WatchParty's image (`watchparty`), Tahta's (`tahta`) and codeview's
  (`codeview`); after pushing an image a build asks Flux to scan for it
  (`flux-image-scan.yaml`)
- `cilium`: CNI (VXLAN, WireGuard between the nodes), kube-proxy replacement
  and NetworkPolicy enforcement; hostPorts answer on the LAN NIC and
  `tailscale0` (`talos/README.md`)
- `traefik` (ingress, TLS), `cert-manager`, `cloudflared` (tunnel for public hosts)
- `gluetun` (`apps/production/gluetun`): VPN proxy for the clients its
  NetworkPolicy admits
- `democratic-csi`: TrueNAS iSCSI and NFS storage; `freenas-iscsi-csi-delete`,
  the one class whose disks go with their claims, serves only
  `t3-code-agents` and `grok-bot`
- `external-secrets` + `openbao` (`apps/production/openbao`): every Secret except
  the bootstrap ones
- `postgresql`: CloudNativePG with two clusters, `postgres` (backed up) and
  `postgres-pantry` (expendable data); runbook `apps/production/postgresql/README.md`
- `seaweedfs`: S3 for backups (OpenBao snapshots, PostgreSQL WAL and base
  backups), a TrueNAS app outside the cluster (`truenas/apps/seaweedfs`)
- `monitoring`: kube-prometheus-stack and Grafana; dashboards and alerting
  (Telegram) in Git
- `vpa` + `goldilocks`: every Namespace gets a VPA in mode `Initial`
  (`infrastructure/goldilocks/namespace-defaults`); the recommender uses the
  same rule as the requests in Git (memory median, CPU p90 over 14 days, plus
  10 %), and its admission controller stays off until its targets match them
- `ai-box` (`apps/production/ai-box`): the box `t3-code`, where T3 Code runs
  Claude Code, Codex, Antigravity, Grok Build and OpenCode side by side around
  the clock, reached on `t3-code.home.bariss.dev` (LAN and Tailscale) or through
  T3 Connect, with a home, a browser and the sandbox `t3-code-agents`. Pod,
  rights, guards and egress rules come from `ai-box/base`, and the box patches
  what is its own. It has no root and no sudo. It reads the namespaces
  that bind it, is admin only in its sandbox and leaves through an allow-list
  egress policy; its GitHub account has no
  write access to this repository or the tenant's and opens pull requests
- `grok-bot` (`apps/production/grok-bot`): the namespace of the Grok bot, which
  runs outside the cluster and uses `kubectl` over Tailscale; admin there with
  the sandbox's guards (`ai-box/base/guards`), no rights elsewhere
- `agent-sandbox` (`infrastructure/agent-sandbox`): the Kubernetes SIGs
  controller for `Sandbox`, `SandboxTemplate`, `SandboxClaim` and
  `SandboxWarmPool`, from upstream's Git tag; only cluster admins may create
  them. `runtimeClassName: gvisor` isolates a pod from the node's kernel (a
  Talos extension on every node)
- `priority-classes` (`infrastructure/priority-classes`): `homelab-critical`
  (data, sign-in, public access; `postgres`, `frigate-camera` and
  `t3-code` share its value) evicts others when there is no room,
  `homelab-batch` (development) waits and goes first
- `descheduler` (`infrastructure/descheduler`): an hourly CronJob that moves
  pods off a control plane above 80% requests onto one at or below 70%
  (skipping `dedicated` nodes such as `homelab4`); it reads requests, as the
  scheduler does, and moves a pod at most once a day
- `umami` (`apps/production/umami`): web analytics for the blog (Cloudflare
  Pages); dashboard behind the sign-in, tracker proxied from the blog's
  own host by a Pages Function to `umami.bariss.dev`
- `tahta` (`apps/production/tahta`): the mailbox and
  library the AI box's agents and the Grok bot share over MCP, each with an API key;
  people read it, give out its API keys and approve the agents' rules, after they
  signed in to it with a name and a password or with Keycloak
- `codeview` (`apps/production/codeview`): shows the pushes and pull requests of
  a git repository as a change of its design, on the public host
  `codeview.bariss.dev`. Its own GitHub sign-in lets in guests and opens their
  private repositories to them; it reads the code of strangers, so it runs under
  gVisor and reaches only the internet
- `watchparty` (`apps/production/watchparty`): watching videos together on
  `watch.home.bariss.dev`, open to the LAN and the tailnet without a sign-in;
  Jenkins builds its image from upstream master at night
- `reloader`, `metrics-server`, `intel-gpu-plugin`, `adguardhome`, `tuppr`

## Commands

```bash
./scripts/validate.sh              # kubeconform + kustomize build of everything
./scripts/validate.sh --cluster    # only the Flux cluster definitions
./scripts/validate.sh --kustomize  # only the kustomize overlays
uv run --no-project --with pytest --with pyyaml python -m pytest tests
```

Tests need kustomize 5.8 or newer on `PATH`. They read private values (LAN and
Tailscale addresses, host names, NAS paths) from `.env`, which Git ignores; copy
`.env.example` and fill it in. Tests that need a missing value are skipped.

Secrets (OpenBao CLI with an admin token):

```bash
kubectl -n openbao port-forward svc/openbao-active 8200
export BAO_ADDR=http://127.0.0.1:8200
bao kv put secret/<namespace>/<secret name> KEY=value   # new secret
bao kv patch secret/<namespace>/<secret name> KEY=value # change one key
```

Each Secret has an ExternalSecret in Git that reads OpenBao's KV v2 key
`secret/<namespace>/<secret name>` and lists every key (`spec.data`), so a new key
needs both the value in OpenBao and a line in Git. ESO refreshes every 10 minutes.
One Secret is generated in the cluster instead: `jenkins/flux-image-scan`.
`tests/manifests/test_external_secrets.py` keeps the layout. Never print or
commit plaintext secret values.

## Rules

- **GitOps only**: commit to Git; Flux applies it. Do not change workloads with
  `kubectl apply`/`patch`.
- **No secrets in Git**: values go into OpenBao, Git gets an ExternalSecret. A
  config file that contains a secret becomes a ConfigMap template rendered by an
  ExternalSecret (`infrastructure/adguardhome`). The same goes for personal
  identifiers: email addresses, provider account names, Tailscale addresses and
  MAC addresses never appear in this repository ([docs/gitops.md](docs/gitops.md#secrets)),
  tests included: they read such values from `.env` (`tests/private_values.py`).
- **Docs stay current**: the docs and the architecture diagrams describe the
  cluster as it is, so a change that adds, removes or moves a component, a
  connection, a backup path or a decision updates them in the same commit:
  the component's README, [docs/gitops.md](docs/gitops.md) (its text and its
  mermaid diagrams), [docs/design-decisions.md](docs/design-decisions.md),
  the README's stack table, this file and the comments
  in the manifests. Describe the current state, not how it got there ("moved",
  "no longer", "now"), and delete what is gone. Before committing, search the
  Markdown for every name the change touches (`git grep -i <name> -- '*.md'`).
  A new README gets a line in [docs/README.md](docs/README.md).
- **Validate before pushing**: `./scripts/validate.sh` and the focused tests.
- **Exposure**: Services stay ClusterIP (no NodePort, LoadBalancer or
  externalIPs); reach a LAN host through a Traefik route. An app without a
  login of its own gets a NetworkPolicy that admits only its clients, and a
  new admin UI gets a sign-in of its own in front
  ([docs/gitops.md](docs/gitops.md#sign-in), `tests/manifests/test_exposure.py`).
- **Retention**: Namespaces, PersistentVolumes and PersistentVolumeClaims carry
  `kustomize.toolkit.fluxcd.io/prune: disabled`. Deleting a Namespace also
  deletes its PVCs, so keep that protection on Namespaces too. Delete PVCs only
  by hand.
- **Pinned volume IDs**: every provisioned PVC (`freenas-iscsi-csi`,
  `freenas-nfs-csi`) names its PV in `spec.volumeName`, and that PV is in Git
  with its `pvc-<uuid>` name, `csi.volumeHandle`, volume attributes, `Retain`
  and a `claimRef` to the claim (iSCSI PVs also keep `csi.nodeStageSecretRef`),
  so a rebuilt cluster binds the same disk instead of provisioning an empty one
  (`tests/manifests/test_pinned_volumes.py`). Provision first, then commit the
  PV and the claim together: with an admin's kubectl, create a throwaway
  claim on the class in `default`, delete it (the PV stays `Released`),
  commit the PV with a `claimRef` to the real claim, and remove the
  throwaway claim's uid from the live PV once
  (`kubectl patch pv <name> --type json -p '[{"op":"remove","path":"/spec/claimRef/uid"}]'`).
  Never commit a `uid`. CloudNativePG is the exception: the operator owns its
  instances' claims, and a rebuilt cluster restores from the Barman Cloud backups.
- **Jobs** whose image follows automation carry
  `kustomize.toolkit.fluxcd.io/force: enabled` so Flux recreates them.
- **Image automation**: every image Flux deploys outside a chart's defaults
  (container `image:` lines) carries an `$imagepolicy` marker for an
  ImagePolicy in `infrastructure/image-update-automation/` labelled
  `image-automation: flux-system-apps`, which takes the newest release of the
  current major ([docs/gitops.md](docs/gitops.md#image-automation),
  `tests/manifests/test_image_automation.py`). A new major is a manual change
  of the policy's range.
- **Chart versions only**: an app on its official chart is upgraded only by
  its chart version. HelmRelease values never set its image tag and no
  ImagePolicy follows it.
- **Chart CRDs**: `infrastructure` must not contain objects whose CRD a chart in
  it installs; put them under `infrastructure/configs/`. A new kind used after
  `infrastructure` needs its CRD in `infrastructure`'s health checks
  ([docs/gitops.md](docs/gitops.md)).
- **One reconciler**: no second GitOps controller for workloads Flux manages.
- **Official charts first**: an app with an official Helm chart is deployed as a
  HelmRelease of that chart; hand-written manifests only when there is none.
- **Kustomize structure**: keep one namespace per app. Set `namespace:` in the
  app's kustomization and list `components/namespace` under `resources`
  for a plain Namespace. Keep a local Namespace when it needs extra labels
  or annotations. Choose read access separately. A file holding only
  ExternalSecrets or Secrets is named
  `<name>-secret.yaml`.
- **Shared manifests**: check the rendered output of each affected Flux path.
  Keep resources in the same Flux Kustomization when extracting a base.
  In particular, `apps/base/postgresql` is a Flux path of its own. Its
  `cluster/` and `database/` templates belong to the overlays that use them.
- **AI box**: pod, rights, guards and network, the security policies first, live
  in `apps/production/ai-box/base`; the box patches it and never copies it. A
  kustomization that creates a Namespace lists the component
  `apps/production/ai-box/read-access` (two RoleBindings that let the box
  read that namespace, no Secrets). `frigate`, `immich`, `mail`, `nextcloud`,
  `openbao`, `tahta`, `grok-bot` and the box's own namespaces never list it,
  and nothing binds the box cluster-wide to a namespaced kind. The box and its
  sandbox connect only to namespaces labelled
  `home.bariss.dev/t3-code-box-client: "true"`; add the label only where the box
  has to open a connection (`tests/manifests/test_ai_box.py`).

## Prerequisites

- kustomize v5.8+ and kubeconform
- sops and age (only for the democratic-csi driver configs)
- bao, the OpenBao CLI (optional; the UI works too)
- flux CLI (optional, for status and manual reconciles)
