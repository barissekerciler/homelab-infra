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
- The ClusterSecretStore `openbao` does not serve this namespace.
- The egress NetworkPolicy `claude-agents-egress`, an allow list with the
  box's own rules apart from the one for its browser: the internet without
  any private address range, the nodes on the ports of the Kubernetes API,
  AdGuard and Traefik, cluster DNS and the pods of namespaces labelled
  `home.bariss.dev/claude-box-client: "true"`. It selects every pod here,
  whatever labels the pod carries. Cilium enforces it (`talos/README.md`);
  `scripts/check-network-policies.sh` proves it with a throwaway pod here on
  each node.

Nothing here holds a credential the box must not see: it reads the Secrets of
this namespace. A pod whose image needs a pull secret, such as the box's
browser, runs elsewhere
([claude-code](../claude-code/README.md#claude-browser)).
