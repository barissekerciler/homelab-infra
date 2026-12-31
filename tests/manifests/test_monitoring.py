"""Prometheus and Grafana: no node pinning, data kept, Grafana with Keycloak and a login of its own."""

import json
from pathlib import Path
import re
import subprocess
import sys

import yaml

from flux_build import rendered


ROOT = Path(__file__).resolve().parents[2]


def resource(kind, name, namespace="monitoring", path="infrastructure"):
    rows = [row for row in rendered(path) if row["kind"] == kind and row["metadata"]["name"] == name
            and row["metadata"].get("namespace") == namespace]
    assert len(rows) == 1, f"expected one {kind}/{namespace}/{name}, found {len(rows)}"
    return rows[0]


def test_nothing_is_pinned_to_a_node():
    for name in ("kube-prometheus-stack", "grafana"):
        text = yaml.safe_dump(resource("HelmRelease", name)["spec"]["values"])
        for key in ("nodeSelector", "nodeName", "affinity", "kubernetes.io/hostname"):
            assert key not in text, f"{name} sets {key}"


def test_prometheus_keeps_control_plane_scrapes_off_and_data_on_iscsi():
    # Talos binds the controller manager, scheduler and etcd metrics to
    # localhost, and Cilium replaces kube-proxy, so none has a target.
    values = resource("HelmRelease", "kube-prometheus-stack")["spec"]["values"]
    for component in ("kubeControllerManager", "kubeScheduler", "kubeProxy", "kubeEtcd"):
        assert values[component] == {"enabled": False}, component
    spec = values["prometheus"]["prometheusSpec"]
    claim = spec["storageSpec"]["volumeClaimTemplate"]["spec"]
    assert claim["storageClassName"] == "freenas-iscsi-csi"
    assert values["grafana"]["forceDeployDatasources"] is True


def test_grafana_keeps_a_login_of_its_own():
    # The way in while Keycloak is down.
    values = resource("HelmRelease", "grafana")["spec"]["values"]
    ini = values["grafana.ini"]
    assert "auth.proxy" not in ini
    assert ini.get("auth.anonymous", {}).get("enabled", False) is False
    assert ini.get("auth", {}).get("disable_login_form", False) is False
    assert values["admin"]["existingSecret"] == "grafana-admin"


def test_grafanas_own_account_leaves_the_names_of_people_to_keycloak():
    # Grafana makes no account for somebody from Keycloak whose name is taken: "User sync failed".
    own = resource("ExternalSecret", "grafana-admin")["spec"]["target"]["template"]
    assert own == {"mergePolicy": "Merge", "data": {"admin-user": "admin"}}
    realm = resource("KeycloakRealmImport", "home", "keycloak", "apps/production")["spec"]["realm"]
    assert "admin" not in {user["username"] for user in realm["users"]}


def test_grafana_signs_in_with_keycloak():
    values = resource("HelmRelease", "grafana")["spec"]["values"]
    oauth = values["grafana.ini"]["auth.generic_oauth"]
    client = resource("KeycloakOIDCClient", "grafana", "keycloak", "apps/production")
    server = resource("Keycloak", "keycloak", "keycloak", "apps/production")["spec"]["hostname"]["hostname"]
    openid = f"{server}/realms/{client['spec']['realm']}/protocol/openid-connect"
    assert oauth["enabled"] is True and oauth["client_id"] == "grafana"
    assert [oauth[key] for key in ("auth_url", "token_url", "api_url")] == [
        f"{openid}/{path}" for path in ("auth", "token", "userinfo")]
    root = values["grafana.ini"]["server"]["root_url"]
    assert client["spec"]["client"]["redirectUris"] == [f"{root}/login/generic_oauth"]


def test_only_the_role_admin_opens_grafana():
    oauth = resource("HelmRelease", "grafana")["spec"]["values"]["grafana.ini"]["auth.generic_oauth"]
    # Grafana asks the ID token first, which has no roles: a fallback such as
    # "|| 'Viewer'" would let everybody in and never reach the access token.
    assert oauth["role_attribute_path"] == "contains(realm_access.roles[*], 'admin') && 'Admin'"
    assert oauth["role_attribute_strict"] is True


def test_grafana_and_keycloak_read_the_same_generated_secret():
    mine = resource("ExternalSecret", "keycloak-grafana")["spec"]
    keycloaks = resource("ExternalSecret", "keycloak-grafana", "keycloak", "apps/production")["spec"]
    assert mine["data"] == keycloaks["data"]
    labels = keycloaks["target"]["template"]["metadata"]["labels"]
    assert labels == {"operator.keycloak.org/kind": "KeycloakOIDCClient"}
    push = resource("PushSecret", "keycloak-grafana", "postgresql", "apps/production")["spec"]
    assert push["updatePolicy"] == "IfNotExists"
    [item], [read] = push["data"], mine["data"]
    assert item["match"]["remoteRef"] == {"remoteKey": read["remoteRef"]["key"], "property": read["remoteRef"]["property"]}
    # Through the environment: values in grafana.ini end up in a ConfigMap.
    values = resource("HelmRelease", "grafana")["spec"]["values"]
    assert "client_secret" not in values["grafana.ini"]["auth.generic_oauth"]
    assert values["envValueFrom"]["GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET"] == {
        "secretKeyRef": {"name": "keycloak-grafana", "key": read["secretKey"]}}


def test_rules_that_never_fit_these_nodes_are_off():
    disabled = resource("HelmRelease", "kube-prometheus-stack")["spec"]["values"]["defaultRules"]["disabled"]
    assert {"KubeCPUOvercommit", "KubeMemoryOvercommit", "PrometheusNotConnectedToAlertmanagers"} <= {
        name for name, off in disabled.items() if off is True}


def test_homelab_dashboard_is_provisioned():
    config = resource("ConfigMap", "grafana-dashboards-homelab")
    assert config["metadata"]["labels"] == {"grafana_dashboard": "1"}
    dashboard = json.loads(config["data"]["homelab.json"])
    targets = [target for panel in dashboard["panels"] for target in panel.get("targets", [])]
    assert targets and all(target["datasource"] == {"type": "prometheus", "uid": "prometheus"}
                           for target in targets)
    # Volume usage comes from the kubelet job only; other jobs can repeat the series.
    for target in targets:
        if "kubelet_volume_stats" in target["expr"]:
            assert 'kubelet_volume_stats_used_bytes{job="kubelet"}' in target["expr"]


def test_dashboard_json_matches_its_generator(tmp_path):
    out = tmp_path / "homelab.json"
    subprocess.run([sys.executable, str(ROOT / "infrastructure/monitoring/dashboards/homelab.py"), str(out)],
                   check=True, capture_output=True, timeout=60)
    committed = (ROOT / "infrastructure/monitoring/dashboards/homelab.json").read_bytes()
    assert out.read_bytes() == committed, "run infrastructure/monitoring/dashboards/homelab.py"


def test_node_panels_pick_their_job():
    dashboard = json.loads(resource("ConfigMap", "grafana-dashboards-homelab")["data"]["homelab.json"])
    found = [(panel["title"], target["expr"]) for panel in dashboard["panels"] for target in panel.get("targets", [])
             if re.search(r"\bnode_(cpu|memory|filesystem|network|hwmon|thermal|load1|disk|zfs)", target["expr"])]
    assert found
    for title, expr in found:
        # The NAS's node-exporter would otherwise show up as another cluster node.
        assert 'job="node-exporter"' in expr or 'job="truenas"' in expr, (title, expr)


def test_node_tile_is_green_only_with_every_node_ready():
    panels = {panel["title"]: panel for panel in json.loads(
        resource("ConfigMap", "grafana-dashboards-homelab")["data"]["homelab.json"])["panels"]
        if panel["type"] != "row"}
    nodes = {target["legendFormat"].split()[0] for target in panels["Disk (/var)"]["targets"]}
    tile = panels["Nodes ready"]
    assert tile["fieldConfig"]["defaults"]["thresholds"]["steps"][-1]["value"] == len(nodes) == 4
    assert f"(of {len(nodes)})" in tile["description"]
    assert "`talosctl -n <IP> version`" in panels["Nodes"]["description"]


def test_truenas_is_scraped_without_per_dataset_series():
    scrape = resource("ScrapeConfig", "truenas", path="infrastructure/configs")["spec"]
    assert scrape["jobName"] == "truenas"
    assert {"sourceLabels": ["__name__"], "action": "drop", "regex": "node_zfs_zpool_dataset_.+"}         in scrape["metricRelabelings"]


ALERTING = ROOT / "infrastructure/monitoring/alerting"


def alerting_files():
    config = resource("ConfigMap", "grafana-alerting")
    assert config["metadata"]["labels"] == {"grafana_alert": "1"}
    return config["data"]


def alert_rules():
    [group] = json.loads(alerting_files()["rules.json"])["groups"]
    return group["rules"]


def test_grafana_loads_alerting_from_labelled_configmaps():
    values = resource("HelmRelease", "grafana")["spec"]["values"]
    assert values["sidecar"]["alerts"] == {"enabled": True, "label": "grafana_alert", "labelValue": "1"}
    assert set(alerting_files()) == {"rules.json", "contact-points.yaml", "policies.yaml", "templates.yaml"}


def test_alert_rules_json_matches_its_generator(tmp_path):
    out = tmp_path / "rules.json"
    subprocess.run([sys.executable, str(ALERTING / "alerts.py"), str(out)], check=True, capture_output=True,
                   timeout=60)
    assert out.read_bytes() == (ALERTING / "rules.json").read_bytes(), "run infrastructure/monitoring/alerting/alerts.py"


def test_alert_rules_query_prometheus_and_say_what_fired():
    rules = alert_rules()
    assert len({rule["uid"] for rule in rules}) == len(rules) >= 10
    for rule in rules:
        query, reduce, threshold = rule["data"]
        assert query["datasourceUid"] == "prometheus" and query["model"]["instant"] is True, rule["uid"]
        assert reduce["model"]["type"] == "reduce" and threshold["model"]["type"] == "threshold", rule["uid"]
        assert rule["condition"] == threshold["refId"], rule["uid"]
        assert rule["annotations"]["summary"] and rule["annotations"]["description"], rule["uid"]
        # The message template is HTML for Telegram.
        assert not re.search(r"[<>&]", "".join(rule["annotations"].values())), rule["uid"]
        if rule["uid"] == "prometheus-alerts":
            # Prometheus' own severity routes the forwarded alerts.
            assert rule["labels"] == {}
        else:
            assert rule["labels"]["severity"] in {"critical", "warning"}, rule["uid"]


def test_every_critical_prometheus_alert_is_forwarded():
    [forward] = [rule for rule in alert_rules() if rule["uid"] == "prometheus-alerts"]
    expr = forward["data"][0]["model"]["expr"]
    assert 'ALERTS{alertstate="firing",severity="critical"} or' in expr
    # Jenkins is watched: a stuck pod there means CI is stuck.
    assert 'severity="warning",namespace!~"grok-bot|t3-code-agents|.+-dev"' in expr
    assert forward["noDataState"] == "OK"


def test_backups_alert_when_their_metrics_are_missing():
    rules = {rule["uid"]: rule for rule in alert_rules()}
    for uid in ("postgres-backup-stale", "backup-job-late", "truenas-down", "prometheus-unreachable"):
        assert rules[uid]["noDataState"] == "Alerting", uid
        assert rules[uid]["labels"]["severity"] == "critical", uid


def test_critical_alerts_ring_and_warnings_arrive_silently():
    [policy] = yaml.safe_load(alerting_files()["policies.yaml"])["policies"]
    assert policy["receiver"] == "telegram-warning"
    assert policy["routes"] == [{"receiver": "telegram-critical", "object_matchers": [["severity", "=", "critical"]],
                                 "repeat_interval": "4h"}]
    points = {point["name"]: point["receivers"] for point in
              yaml.safe_load(alerting_files()["contact-points.yaml"])["contactPoints"]}
    assert set(points) == {"telegram-critical", "telegram-warning"}
    for name, [receiver] in points.items():
        assert receiver["type"] == "telegram"
        assert receiver["settings"]["message"] == '{{ template "telegram.message" . }}'
        assert receiver["settings"].get("disable_notifications", False) is (name == "telegram-warning")
    assert '{{ define "telegram.message" ' in alerting_files()["templates.yaml"]


def test_telegram_credentials_come_from_openbao():
    for receivers in [point["receivers"] for point in
                      yaml.safe_load(alerting_files()["contact-points.yaml"])["contactPoints"]]:
        settings = receivers[0]["settings"]
        assert settings["bottoken"] == "${TELEGRAM_BOT_TOKEN}"
        assert settings["chatid"] == "${TELEGRAM_CHAT_ID}"
    env = resource("HelmRelease", "grafana")["spec"]["values"]["envValueFrom"]
    assert env["TELEGRAM_BOT_TOKEN"] == {"secretKeyRef": {"name": "grafana-telegram", "key": "bot-token"}}
    assert env["TELEGRAM_CHAT_ID"] == {"secretKeyRef": {"name": "grafana-telegram", "key": "chat-id"}}
    secret = resource("ExternalSecret", "grafana-telegram")["spec"]
    assert {item["secretKey"] for item in secret["data"]} == {"bot-token", "chat-id"}


def test_flux_leaves_grafanas_variables_alone():
    # postBuild substitution would replace ${TELEGRAM_BOT_TOKEN} before Grafana sees it.
    [spec] = [row["spec"] for row in yaml.safe_load_all((ROOT / "clusters/homelab/infrastructure.yaml")
                                                        .read_text(encoding="utf-8"))
              if row and row["metadata"]["name"] == "infrastructure"]
    assert spec["path"] == "./infrastructure" and "postBuild" not in spec


def test_reloader_restarts_everything_but_prometheus():
    # The rule files ConfigMap changes with every PrometheusRule; the
    # config-reloader loads it, a restart would take Prometheus down.
    values = resource("HelmRelease", "kube-prometheus-stack")["spec"]["values"]
    assert values["prometheus"]["annotations"] == {"reloader.stakater.com/auto": "false"}
    reloader = yaml.safe_load((ROOT / "infrastructure/reloader/release.yaml").read_text(encoding="utf-8"))
    assert reloader["spec"]["values"]["reloader"]["autoReloadAll"] is True
