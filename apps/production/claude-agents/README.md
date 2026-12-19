# claude-agents

The Claude Code box's sandbox (apps/production/claude-code). The box is admin
here, within the limits in `limits.yaml`:

- The LimitRange gives every container its memory as request and limit, a
  CPU request (10m unless set) and a ceiling of two cores, and caps what it
  writes to the node's disk (1Gi unless set, at most 20Gi).
- The ResourceQuota caps pods (40), requested CPU (2 cores) and memory
  (14Gi), the nodes' ephemeral storage (20Gi requested, 50Gi in limits),
  objects that live in etcd (Secrets, ConfigMaps, Services, ServiceAccounts,
  workloads, Roles and RoleBindings), PersistentVolumeClaims (10) and their
  requested storage (200Gi). `limits.yaml` says how the numbers were chosen.
- Claims may use only the StorageClass `freenas-iscsi-csi-delete`, whose
  reclaim policy is `Delete`, so deleting a claim deletes its zvol on the
  NAS. Every other class has a quota of 0 claims here; on a `Retain` class a
  deleted claim would leave its disk behind, outside the quota. A test
  (`tests/manifests/test_claude_code.py`) fails when a class in Git is
  missing from the quota.

The ConfigMap `box-job` (`job-configmap.yaml`) names the image the box's
`job.sh` starts its pods from; image automation keeps it on the newest uv
release.

Guards:
- Baseline Pod Security: no privileged pods, hostPath or host network.
- `admission.yaml`, for every user:
  - no NFS or iSCSI volumes;
  - pods set no `priorityClassName` or `homelab-batch`, so nothing here
    evicts a workload at priority 0 or above. A pod without a class runs at
    0, above `homelab-batch` (-100), so it can still evict a
    `homelab-batch` pod in another namespace when a node is full;
  - Services only as ClusterIP, without externalIPs, so nothing here opens a
    port on the nodes.
- `admission.yaml`, for every user except Flux's kustomize-controller, which
  applies and prunes what Git holds here, and the namespace controller,
  which empties the namespace if it is ever deleted:
  - no changes to NetworkPolicies or Ingresses;
  - no Flux, External Secrets or cert-manager objects: their controllers
    would apply them with cluster-wide rights (Flux runs without a default
    ServiceAccount, so a Kustomization here would apply as cluster-admin).
  Admin here may bind `admin` to any subject, so the rules do not depend on
  who the box is.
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
