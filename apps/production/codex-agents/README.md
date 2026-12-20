# codex-agents

The Codex box's sandbox ([codex](../codex/README.md)). The box is admin here.
It is [claude-agents](../claude-agents/README.md) under another name, with
manifests of its own: the same LimitRange and ResourceQuota (`limits.yaml`),
the same admission guards (`admission.yaml`), baseline Pod Security, no
OpenBao store and the ConfigMap `box-job` for the box's `job.sh`.
`tests/manifests/test_codex.py` fails when the two differ in anything but
their names.

The egress NetworkPolicy `codex-agents-egress` carries the Codex box's rules
without the one for its browser: the internet without any private address
range, the nodes on the ports of the Kubernetes API, AdGuard and Traefik,
cluster DNS and the pods of namespaces labelled
`home.bariss.dev/codex-box-client: "true"`. The Claude Code box and its
sandbox are not among them, so the two sandboxes do not reach each other.
`scripts/check-network-policies.sh codex-agents` proves it with a throwaway
pod here on each node.
