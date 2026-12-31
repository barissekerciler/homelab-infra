"""Descheduler balances only the general-purpose nodes, off crowded ones."""

from flux_build import rendered


def descheduler_policy():
    [release] = [row for row in rendered("infrastructure") if row["kind"] == "HelmRelease"
                 and row["metadata"]["name"] == "descheduler"]
    return release["spec"]["values"]["deschedulerPolicy"]


def plugin_args(policy, name):
    [profile] = policy["profiles"]
    [plugin] = [cfg for cfg in profile["pluginConfig"] if cfg["name"] == name]
    return plugin["args"]


def test_descheduler_skips_dedicated_nodes():
    # homelab4 carries the dedicated label and taint for a tenant workload;
    # leaving it in would classify it as the lone underutilized node while
    # ordinary pods cannot schedule onto it.
    assert descheduler_policy()["nodeSelector"] == "!dedicated"


def test_low_node_utilization_thresholds_rebalance_control_planes():
    policy = descheduler_policy()
    [profile] = policy["profiles"]
    assert profile["plugins"]["balance"]["enabled"] == ["LowNodeUtilization"]

    args = plugin_args(policy, "LowNodeUtilization")
    assert args["thresholds"] == {"cpu": 70, "memory": 70}
    assert args["targetThresholds"] == {"cpu": 80, "memory": 80}


def test_default_evictor_protects_pvc_and_young_pods():
    args = plugin_args(descheduler_policy(), "DefaultEvictor")
    assert args["nodeFit"] is True
    assert args["minPodAge"] == "24h"
    assert "PodsWithPVC" in args["podProtections"]["extraEnabled"]
