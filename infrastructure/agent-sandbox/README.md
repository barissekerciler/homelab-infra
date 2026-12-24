# agent-sandbox

[Agent Sandbox](https://agent-sandbox.sigs.k8s.io/) from Kubernetes SIGs: a
controller that runs each `Sandbox` as one pod with a stable name and, if
asked, its own disk. The controller runs in `agent-sandbox-system`, with the
extensions on:

| Kind | API group | For |
| --- | --- | --- |
| `Sandbox` | `agents.x-k8s.io/v1beta1` | One pod, with a Service and volumes if asked |
| `SandboxTemplate` | `extensions.agents.x-k8s.io/v1beta1` | A pod template, with a NetworkPolicy for its sandboxes |
| `SandboxClaim` | `extensions.agents.x-k8s.io/v1beta1` | A sandbox from a template |
| `SandboxWarmPool` | `extensions.agents.x-k8s.io/v1beta1` | Sandboxes started ahead of the claims |

The [Antigravity box](../../apps/production/ai-box/antigravity/README.md#sandbox-and-gvisor)
is a `Sandbox`.

## How it is installed

`sync.yaml` applies upstream's `k8s/` directory at a release tag, the source of
the release's `sandbox-with-extensions.yaml`. Image automation moves the Git
tag, the image tag and its digest together, inside major 1. Upstream puts
"Action Required" notes in patch releases too: when sandboxes misbehave after
an update, read the
[release notes](https://github.com/kubernetes-sigs/agent-sandbox/releases).

The sandbox-router, which the SDKs connect through, is not installed.
Upstream's default for it admits every caller without credentials.

## Isolation

- `runtimeClassName: gvisor` (`runtimeclass.yaml`) runs a pod under
  [gVisor](https://gvisor.dev/): its system calls go to a kernel in user space,
  not to the node's. Every node has it through a Talos extension
  (`talos/schematic.yaml`). Nothing sets it for you: a sandbox without it is an
  ordinary runc pod that shares the node's kernel, so set it for any code you
  do not trust. Under gVisor some programs run slower or not at all.
  Services work from gVisor pods only because Cilium translates them at the
  pod's interface (`socketLB` in `infrastructure/cilium/release.yaml`).
- A `Sandbox` gets no NetworkPolicy. A `SandboxTemplate` without
  `networkPolicy` gets upstream's default: in only from the sandbox-router,
  out only to the internet.
- The controller creates pods, Services, claims and NetworkPolicies in every
  namespace, so whoever may create sandboxes in a namespace gets these
  through it. Only cluster admins may: the ClusterRoles `admin` and `edit` do
  not cover the kinds, and the AI boxes cannot create them
  in their sandbox namespaces either.

## Check

```sh
kubectl -n agent-sandbox-system get gitrepository,kustomization.kustomize.toolkit.fluxcd.io,deploy
kubectl get sandboxes -A
```

A throwaway sandbox:

```sh
kubectl apply -f - <<'EOF'
apiVersion: agents.x-k8s.io/v1beta1
kind: Sandbox
metadata:
  name: hello
  namespace: default
spec:
  podTemplate:
    spec:
      runtimeClassName: gvisor
      automountServiceAccountToken: false
      containers:
        - name: main
          image: busybox
          command: [sleep, infinity]
          resources:
            requests: {cpu: 10m, memory: 32Mi}
            limits: {cpu: 100m, memory: 32Mi}
EOF
kubectl -n default wait --for=condition=Ready sandbox/hello --timeout=2m
kubectl -n default exec hello -- dmesg   # "Starting gVisor..."
kubectl -n default delete sandbox hello
```

## Removal

Make the Antigravity box a Deployment under runc first: without the controller
nothing recreates its pod, and without the RuntimeClass no gVisor pod starts.

Removing the directory from Git removes the controller. The CRDs and the
namespace stay (`prune: disabled`), because deleting a CRD deletes every
object of its kind: check `kubectl get sandboxes,sandboxclaims -A`, then
delete them by hand.
