"""The replica finds room on the other node, and tuppr drains only while it is ready."""

from flux_build import find


def test_postgres_preempts_rather_than_waits():
    cluster = find("apps/production/postgresql", "Cluster", "postgres")
    assert cluster["spec"]["affinity"]["podAntiAffinityType"] == "required"
    priority = find("apps/production/postgresql", "PriorityClass", cluster["spec"]["priorityClassName"])
    assert priority["preemptionPolicy"] == "PreemptLowerPriority"
    assert priority["globalDefault"] is False
    assert priority["value"] > 0


def test_tuppr_waits_for_both_instances_and_may_read_them():
    checks = find("infrastructure/tuppr/upgrades", "TalosUpgrade", "cluster")["spec"]["healthChecks"]
    assert any(c["kind"] == "Cluster" and c["name"] == "postgres" and c["namespace"] == "postgresql"
               and "readyInstances" in c["expr"] for c in checks)
    role = find("apps/production/postgresql", "Role", "tuppr-health-check")
    assert {"get", "list", "watch"} <= set(role["rules"][0]["verbs"])
    binding = find("apps/production/postgresql", "RoleBinding", "tuppr-health-check")
    assert binding["subjects"] == [{"kind": "ServiceAccount", "name": "tuppr", "namespace": "system-upgrade"}]
