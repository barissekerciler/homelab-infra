"""homelab's iGPU is shared by the pods that need it."""

from flux_build import find


def test_two_pods_can_share_the_igpu():
    # Jellyfin and Frigate each request gpu.intel.com/i915: "1" on homelab.
    daemonset = find("infrastructure", "DaemonSet", "intel-gpu-plugin")
    plugin = next(
        item for item in daemonset["spec"]["template"]["spec"]["containers"]
        if item["name"] == "intel-gpu-plugin"
    )
    assert "-shared-dev-num=2" in plugin.get("args", [])
