# Tenants

Apps that should not be public live in a separate, private Git repository and
reach the cluster as a [Flux tenant](https://fluxcd.io/flux/installation/configuration/multitenancy/).
This repository is the platform: it runs Flux, the shared infrastructure and
the public apps, and it hands each tenant a namespace, a ServiceAccount, a Git
source and the Kustomizations that build the tenant's repository.

The one tenant, `homelab-private`, holds my own apps and prototype projects
that I don't want public, with their databases and image automation. The split
between platform and apps is deliberate: this repository shows how the cluster
is built, and the private one decides what runs on it besides the public apps.

```
homelab-infra (public)                     homelab-private (private)
tenants/homelab-private/
  kustomization.yaml   namespace           base/         shared app bases
  rbac.yaml            ServiceAccount      production/   built by private-prod
  git-ssh-secret.yaml  deploy key          dev/          built by private-dev
  sync.yaml            GitRepository  ───► components/   kustomize components
                       + Kustomizations
```

The tenant sets `namespace:` and includes `components/namespace` from the
platform repository. Deleting the Namespace would delete the tenant's
Kustomizations and the resources they manage, so Flux pruning is disabled
on the Namespace.

## What a tenant gets

`tenants/<name>/` holds, in the tenant's namespace:

- `GitRepository` `<name>`: the private repository's `main` branch over SSH,
  with a deploy key from OpenBao (`git-ssh-secret.yaml`, key
  `secret/<name>/git-ssh` with `identity`, `identity.pub` and `known_hosts`).
  The key has write access when the tenant runs image automation.
- `Kustomization`s that build directories of that repository (`./production`,
  `./dev`). Each sets `serviceAccountName`, so kustomize-controller applies
  the tenant's objects as the tenant's ServiceAccount, not as itself, and
  depends on the platform Kustomization whose services it uses (`prod`, `dev`).
- The ServiceAccount and its RBAC (`rbac.yaml`).
- A Jenkins job that runs the repository's `Jenkinsfile` (Job DSL in
  `apps/production/jenkins/jcasc.yaml`). It signs in to GitHub as a GitHub App
  of the repository's owner: `homelab-private` belongs to the organization
  `barissekerciler-org`, whose App is the credential `github-app-org`.

The Flux Kustomization `tenants` (`clusters/homelab/tenants.yaml`) applies
`tenants/` after `infrastructure`, so the External Secrets Operator and its
ClusterSecretStore exist.

## What a tenant may use

Tenants build on platform services the same way the public apps do:

- PostgreSQL: `DatabaseRole`, `Database`, `PushSecret` and `ExternalSecret`
  objects in the `postgresql` namespace, against the main cluster `postgres` or
  the pantry `postgres-pantry`, with the shared password store
  (`apps/production/postgresql/README.md`). The namespace's NetworkPolicy
  admits every namespace labelled `home.bariss.dev/postgres-client: "true"`,
  so a tenant namespace with a database sets that label in the tenant's
  repository.
- Secrets: ExternalSecrets against the ClusterSecretStore `openbao`.
- Storage: democratic-csi iSCSI and NFS volumes, pinned as described in
  `AGENTS.md`.
- Ingress: Traefik and the `*.home.bariss.dev` wildcard DNS.
- Sign-in with Keycloak: an oauth2-proxy in the namespace `sign-in` and a client with its
  role in `keycloak` per app, from the tenant's copy of `apps/base/sign-in`
  ([Sign-in](gitops.md#sign-in)).
- The VPN proxy (`apps/production/gluetun`): its NetworkPolicy admits
  Traefik and every namespace labelled `home.bariss.dev/vpn-proxy-client:
  "true"`, so a tenant namespace that browses through it sets that label in
  the tenant's repository.
- The AI box (`apps/production/ai-box`): it reads a tenant namespace when
  two RoleBindings there give its ServiceAccount (`t3-code` in `t3-code`) the
  ClusterRoles `view` and `t3-code-read-namespaced`, and it connects to pods in a
  namespace with its client label (`home.bariss.dev/t3-code-box-client: "true"`). Both are set in the tenant's repository; this
  repository binds the box only in the tenant's own namespace,
  `homelab-private`.
- Image automation: ImageRepositories, ImagePolicies and an
  ImageUpdateAutomation in the tenant's namespace that push to the tenant's
  repository; `$imagepolicy` markers name `<tenant namespace>:<policy>`.
- A node of its own: `homelab4`, a worker whose node patch (in the tenant's
  repository, `talos/nodes/`) sets a label and the NoSchedule taint
  `dedicated`. A tenant workload that tolerates the taint and selects the
  label runs there and nowhere else. Volumes and the iGPU work as on the
  control planes; Traefik runs on the control planes only and reaches a pod
  there through its Service (`talos/README.md`).

## RBAC

The `homelab-private` tenant is trusted and bound to `cluster-admin`. It
creates its own Namespaces and pinned PersistentVolumes, and its database
objects live in the shared `postgresql` namespace; rules narrow enough to mean
something would have to list those namespaces here, in public. The split is
about what the public repository shows, not about isolating a hostile tenant.
Whoever can push to the tenant repository can therefore change anything in the
cluster. The AI box's GitHub account cannot; it opens pull requests
([ai-box](../apps/production/ai-box/README.md#what-the-guards-depend-on)).

The Flux controllers run without the multi-tenancy lockdown flags
(`--no-cross-namespace-refs`, `--default-service-account`): platform
HelmReleases reference HelmRepositories in `flux-system`, and tenant
Kustomizations depend on platform Kustomizations there. Tenant Kustomizations
therefore name their ServiceAccount explicitly.

## Adding a tenant

1. Create the private repository with a `production/` (and optionally `dev/`)
   directory that `kustomize build` accepts.
2. Generate a deploy key (`ssh-keygen -t ed25519 -N '' -f <name>`), add its
   public half to the repository's deploy keys (write access if the tenant runs
   image automation) and store it in OpenBao:

   ```sh
   ssh-keyscan github.com > known_hosts
   bao kv put secret/<name>/git-ssh identity=@<name> identity.pub=@<name>.pub known_hosts=@known_hosts
   ```

3. Copy `tenants/homelab-private/` to `tenants/<name>/`, rename, and list it
   in `tenants/kustomization.yaml`.

## Moving apps into a tenant

An app that moves from this repository into a tenant keeps running if its
objects keep their names and namespaces: the tenant's Kustomization takes them
over. Protect them from pruning first, as in every move to another Kustomization
([CRDs from charts](gitops.md#crds-from-charts)), or suspend the old Kustomization
and resume it once the tenant's has applied them.
