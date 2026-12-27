# Guards

The limits of a namespace where an agent is admin: the AI box's sandbox
`t3-code-agents` and
[grok-bot](../../../grok-bot/README.md). The objects take their names from the
Namespace. `limits.yaml`:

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
  (`tests/manifests/test_ai_box.py`) fails when a class in Git is
  missing from the quota.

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
  who the agent is.
- The ClusterSecretStore `openbao` does not serve these namespaces.
- The egress NetworkPolicy `<namespace>-egress`, an allow list: the internet
  without any private address range, the nodes on the ports of the Kubernetes
  API, AdGuard and Traefik, and cluster DNS. These rules are the box's too and
  come from `../egress`. Each namespace adds what else its pods reach; the
  sandbox adds the namespaces with the box's client label. It selects every pod,
  whatever labels the pod carries. Cilium enforces it (`talos/README.md`);
  `scripts/check-network-policies.sh <namespace>` proves it with a throwaway pod
  on each node.

Nothing in these namespaces holds a credential the agent must not see: it reads
their Secrets. A pod whose image needs a pull secret, such as the box's browser,
runs elsewhere ([Browser](../../README.md#browser)).
