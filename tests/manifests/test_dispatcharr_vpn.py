"""Both Dispatcharr pods reach the internet only through WireGuard to the VPS."""

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "apps/production/media/dispatcharr/deployment.yaml"
TALOS_COMMON = ROOT / "talos/patches/common.yaml"
VPS_PROXY = "http://10.13.13.1:8888"
PEERS = {
    "dispatcharr": ("WEB_PRIVATE_KEY", "10.13.13.2/32"),
    "dispatcharr-celery": ("CELERY_PRIVATE_KEY", "10.13.13.3/32"),
}


def pods():
    return {
        row["metadata"]["name"]: row["spec"]["template"]["spec"]
        for row in yaml.safe_load_all(MANIFEST.read_text(encoding="utf-8"))
        if row and row["kind"] == "Deployment" and row["metadata"]["name"] in PEERS
    }


def env(container):
    return {item["name"]: item.get("value", item.get("valueFrom")) for item in container["env"]}


def cluster_ranges():
    for row in yaml.safe_load_all(TALOS_COMMON.read_text(encoding="utf-8")):
        if row and row.get("kind") == "KubeNetworkConfig":
            return row["podSubnets"] + row["serviceSubnets"]
    raise AssertionError("no KubeNetworkConfig in talos/patches/common.yaml")


def test_gluetun_is_a_native_sidecar_that_starts_first():
    for name, pod in pods().items():
        first = pod["initContainers"][0]
        assert first["name"] == "gluetun", name
        assert first["restartPolicy"] == "Always", name
        # The app starts only once the tunnel answers gluetun's health check.
        assert first["startupProbe"]["exec"]["command"] == ["/gluetun-entrypoint", "healthcheck"], name


def test_each_pod_is_its_own_peer():
    for name, pod in pods().items():
        values = env(pod["initContainers"][0])
        key, address = PEERS[name]
        assert values["VPN_SERVICE_PROVIDER"] == "custom", name
        assert values["VPN_TYPE"] == "wireguard", name
        assert values["WIREGUARD_PRIVATE_KEY"] == {"secretKeyRef": {"name": "dispatcharr-vpn", "key": key}}, name
        assert values["WIREGUARD_ADDRESSES"] == address, name
        for secret_key, item in (("ENDPOINT_IP", "WIREGUARD_ENDPOINT_IP"),
                                 ("SERVER_PUBLIC_KEY", "WIREGUARD_PUBLIC_KEY")):
            assert values[item] == {"secretKeyRef": {"name": "dispatcharr-vpn", "key": secret_key}}, name


def test_only_cluster_ranges_bypass_the_tunnel():
    for name, pod in pods().items():
        values = env(pod["initContainers"][0])
        assert values["FIREWALL_OUTBOUND_SUBNETS"].split(",") == cluster_ranges(), name
        # Cluster DNS: PostgreSQL, Redis and the Services resolve.
        assert values["DNS_KEEP_NAMESERVER"] == "on", name


def test_app_connections_end_at_the_vps_proxy():
    for name, pod in pods().items():
        values = env(next(c for c in pod["containers"] if c["name"] == name))
        assert values["http_proxy"] == values["https_proxy"] == VPS_PROXY, name
        bypass = set(values["no_proxy"].split(","))
        # Dispatcharr's own Services and the cluster ranges stay direct.
        assert {"localhost", "127.0.0.1", "dispatcharr", ".svc", ".cluster.local"} <= bypass, name
        assert set(cluster_ranges()) <= bypass, name


def test_uwsgi_login_shell_reads_the_same_proxy():
    # uWSGI, and the ffmpeg it starts, run under `su -`, which drops the container's env.
    pod = pods()["dispatcharr"]
    web = next(c for c in pod["containers"] if c["name"] == "dispatcharr")
    mount = next(m for m in web["volumeMounts"] if m["mountPath"].startswith("/etc/profile.d/"))
    volume = next(v for v in pod["volumes"] if v["name"] == mount["name"])
    assert volume["configMap"]["name"] == "dispatcharr-proxy-env"
    profile = (MANIFEST.parent / mount["subPath"]).read_text(encoding="utf-8")
    exported = dict(line.removeprefix("export ").split("=", 1)
                    for line in profile.splitlines() if line.startswith("export "))
    values = env(web)
    assert exported == {name: values[name] for name in ("http_proxy", "https_proxy", "no_proxy")}


def test_only_the_web_and_redis_ports_accept_connections():
    web = pods()["dispatcharr"]
    ports = {str(p["containerPort"]) for c in web["initContainers"] + web["containers"]
             for p in c.get("ports", []) if p["name"] in ("http", "redis")}
    assert set(env(web["initContainers"][0])["FIREWALL_INPUT_PORTS"].split(",")) == ports == {"9191", "6379"}
    assert "FIREWALL_INPUT_PORTS" not in env(pods()["dispatcharr-celery"]["initContainers"][0])
