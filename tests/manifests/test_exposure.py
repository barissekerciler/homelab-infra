"""Nothing answers on the network that should not: the tunnel, NodePorts, open proxies and status ports."""

import yaml

from flux_build import find as one, rendered


def ingress_from(policy):
    return [peer for rule in policy["spec"]["ingress"] for peer in rule["from"]]


def test_the_tunnel_never_serves_home_hosts():
    config = yaml.safe_load(one("infrastructure", "ConfigMap", "cloudflared")["data"]["config.yaml"])
    hostnames = [rule.get("hostname") for rule in config["ingress"]]
    # cloudflared matches "*.bariss.dev" by suffix, so the home block must come first.
    home = hostnames.index("*.home.bariss.dev")
    assert config["ingress"][home]["service"] == "http_status:404"
    assert home < hostnames.index("*.bariss.dev")
    deployment = one("infrastructure", "Deployment", "cloudflared")
    env = {row["name"]: row.get("value") for row in deployment["spec"]["template"]["spec"]["containers"][0]["env"]}
    # debug logs the headers of all public traffic.
    assert env["TUNNEL_LOGLEVEL"] == "info"


def test_no_service_answers_on_node_ports():
    for path in ("infrastructure", "apps/production", "apps/dev"):
        for row in rendered(path):
            if row["kind"] == "Service":
                assert row["spec"].get("type", "ClusterIP") == "ClusterIP", row["metadata"]["name"]


def test_passwordless_services_admit_only_their_clients():
    gluetun = one("apps/production", "NetworkPolicy", "gluetun")
    # Traefik by name; tenant namespaces by a label they set themselves, so
    # this repository names none of them.
    assert ingress_from(gluetun) == [
        {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}},
        {"namespaceSelector": {"matchLabels": {"home.bariss.dev/vpn-proxy-client": "true"}}},
    ]


def test_node_metrics_need_a_token():
    values = one("infrastructure", "HelmRelease", "kube-prometheus-stack")["spec"]["values"]["prometheus-node-exporter"]
    # Host network: without the proxy, 9100 answers anyone on the LAN.
    assert values["kubeRBACProxy"]["enabled"] is True
    monitor = values["prometheus"]["monitor"]
    assert monitor["scheme"] == "https" and monitor["bearerTokenFile"].endswith("serviceaccount/token")
    role = one("infrastructure", "Role", "node-exporter-metrics")
    [rule] = role["rules"]
    assert rule["verbs"] == ["get"] and rule["resourceNames"] == ["kube-prometheus-stack-prometheus-node-exporter"]
    binding = one("infrastructure", "RoleBinding", "node-exporter-metrics")
    assert binding["subjects"] == [{"kind": "ServiceAccount", "name": "kube-prometheus-stack-prometheus",
                                    "namespace": "monitoring"}]


def test_vikunja_has_no_open_sign_up():
    values = one("apps/production", "HelmRelease", "vikunja")["spec"]["values"]
    config = yaml.safe_load(values["vikunja"]["configMaps"]["config"]["data"]["config.yml"])
    assert config["service"]["enableregistration"] is False


def test_app_namespaces_admit_only_their_own_pods_and_traefik():
    namespaces = {"apps/production": {"immich", "nextcloud", "vikunja", "redlib", "openbao", "jenkins"},
                  "infrastructure": {"goldilocks", "cloudflare", "oauth2-proxy-home-bariss-dev"}}
    for path, expected in namespaces.items():
        policies = [row for row in rendered(path)
                    if row["kind"] == "NetworkPolicy" and row["metadata"]["name"] == "app-ingress"]
        assert {row["metadata"]["namespace"] for row in policies} == expected
        for policy in policies:
            assert policy["spec"]["podSelector"] == {}
            assert ingress_from(policy) == [
                {"podSelector": {}},
                {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]


def test_jellyfin_and_seerr_admit_only_media_and_traefik():
    # Per app, not for the namespace: policies add up, and a tenant keeps
    # stricter ones for its own apps in media.
    selectors = {"jellyfin": {"app.kubernetes.io/name": "jellyfin"}, "seerr": {"app": "seerr"}}
    policies = {row["metadata"]["name"]: row for row in rendered("apps/production")
                if row["kind"] == "NetworkPolicy" and row["metadata"]["namespace"] == "media"}
    assert set(policies) == set(selectors)
    for name, labels in selectors.items():
        assert policies[name]["spec"]["podSelector"] == {"matchLabels": labels}
        assert policies[name]["spec"]["ingress"] == [{"from": [
            {"podSelector": {}},
            {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]}]
    assert one("apps/production", "Deployment", "seerr")["spec"]["template"]["metadata"]["labels"] == selectors["seerr"]
