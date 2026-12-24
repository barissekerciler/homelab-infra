"""Tahta: only the boxes and the Grok bot write, under their own names; people read and give out keys behind the GitHub sign-in."""

import tomllib

import test_claude_code as claude
from test_ai_boxes import template
from private_values import home, oauth2_proxy_url


APP = "apps/production/tahta"
BOXES = ("claude-code", "codex", "antigravity", "t3-code")
URL = "http://tahta.tahta.svc.cluster.local:8765/mcp/"


def one(kind, name, path=APP):
    [row] = [row for row in claude.build(path) if row["kind"] == kind and row["metadata"]["name"] == name]
    return row


def namespace(name):
    return {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": name}}}


def test_only_the_agents_and_traefik_reach_the_server():
    spec = one("NetworkPolicy", "tahta")["spec"]
    assert spec["podSelector"] == {} and spec["policyTypes"] == ["Ingress", "Egress"]
    mcp, web = spec["ingress"]
    assert mcp == {"from": [
        *(namespace(box) | {"podSelector": {"matchLabels": {"app": box}}} for box in BOXES),
        namespace("grok-bot")], "ports": [{"protocol": "TCP", "port": 8765}]}
    assert web == {"from": [namespace("traefik")], "ports": [
        {"protocol": "TCP", "port": 8765}, {"protocol": "TCP", "port": 8080}]}


def test_the_server_reaches_only_postgresql_dns_and_the_webhooks():
    postgres, dns, boxes, others = one("NetworkPolicy", "tahta")["spec"]["egress"]
    assert postgres == {"to": [namespace("postgresql")], "ports": [{"protocol": "TCP", "port": 5432}]}
    assert dns == claude.DNS
    assert boxes == {"to": [namespace(box) | {"podSelector": {"matchLabels": {"app": box}}}
                            for box in BOXES], "ports": [{"protocol": "TCP", "port": 8787}]}
    [internet] = others["to"]
    assert internet["ipBlock"]["cidr"] == "0.0.0.0/0"
    assert {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"} <= set(internet["ipBlock"]["except"])
    assert others["ports"] == [{"protocol": "TCP", "port": 443}]


def test_only_the_server_reads_a_secret_webhook():
    pod = one("Deployment", "tahta")["spec"]["template"]["spec"]
    [container] = pod["containers"]
    assert {"name": "WEBHOOK_DIR", "value": "/webhooks"} in container["env"]
    assert {"name": "webhook-grok", "mountPath": "/webhooks/grok", "readOnly": True} in container["volumeMounts"]
    assert {"name": "webhook-grok", "secret": {"secretName": "webhook-grok", "optional": True}} in pod["volumes"]


def test_people_make_every_key_and_a_box_has_only_its_own():
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value", row.get("valueFrom")) for row in container["env"]}
    assert env["MANAGE_KEYS"] == "true"
    assert "AGENTS" not in env
    assert not [row for row in claude.build(APP) if row["metadata"]["name"].startswith("tahta-key")]
    keys = {box: {"TAHTA_KEY": "TAHTA_KEY"} for box in BOXES}
    keys["t3-code"] = {f"TAHTA_KEY_{name}": name for name in ("CLAUDE", "CODEX", "ANTIGRAVITY", "GROK", "OPENCODE")}
    for box in BOXES:
        path = f"apps/production/ai-box/{box}"
        [container] = template(claude.build(path), box)["spec"]["containers"]
        mine = {row["name"]: row["valueFrom"]["secretKeyRef"] for row in container["env"]
                if row["name"].startswith("TAHTA_KEY")}
        assert {name: (ref["name"], ref["key"]) for name, ref in mine.items()} == {
            name: ("tahta-key", key) for name, key in keys[box].items()}
        assert {(row["secretKey"], row["remoteRef"]["key"], row["remoteRef"]["property"])
                for row in one("ExternalSecret", "tahta-key", path)["spec"]["data"]} == {
            (key, f"{box}/tahta-key", key) for key in keys[box].values()}
        assert [row["metadata"]["name"] for row in claude.build(path) if row["kind"] == "ExternalSecret"
                and row["metadata"]["name"].startswith("tahta")] == ["tahta-key"]


def test_every_session_starts_with_the_page_from_git():
    pod = one("Deployment", "tahta")["spec"]["template"]["spec"]
    [container] = pod["containers"]
    [volume] = [row for row in pod["volumes"] if "configMap" in row]
    assert {"name": "LIBRARY_DIR", "value": "/library"} in container["env"]
    assert {"name": volume["name"], "mountPath": "/library", "readOnly": True} in container["volumeMounts"]
    [item] = volume["configMap"]["items"]
    assert item["path"] == "general/start.md"
    assert one("ConfigMap", volume["configMap"]["name"])["data"][item["key"]].startswith("# ")


def test_no_agent_has_rights_in_the_namespace():
    assert not [row for row in claude.build(APP) if row["kind"] == "RoleBinding"]


def test_people_sign_in_first_and_write_only_keys_and_who_is_woken():
    route = one("IngressRoute", "tahta")["spec"]
    assert route["entryPoints"] == ["websecure"]
    [_, rule] = route["routes"]
    assert rule["match"] == (
        f"Host(`{home('tahta')}`) && (Method(`GET`) || (Method(`POST`) && (PathPrefix(`/keys`) || PathPrefix(`/waking`))))")
    assert rule["middlewares"][0] == {"name": "tahta-auth"}
    assert rule["services"] == [{"name": "tahta", "port": 8080}]
    assert one("Middleware", "tahta-auth")["spec"]["forwardAuth"]["address"] == oauth2_proxy_url()


def test_agents_outside_the_cluster_need_only_a_key():
    [rule, _] = one("IngressRoute", "tahta")["spec"]["routes"]
    assert rule["match"] == f"Host(`{home('tahta')}`) && (Path(`/mcp`) || Path(`/mcp/`))"
    assert rule["priority"] == 1000
    assert rule["middlewares"] == [{"name": "tahta-strip-cookie"}]
    assert rule["services"] == [{"name": "tahta", "port": 8765}]
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value") for row in container["env"]}
    assert home("tahta") in env["ALLOWED_HOSTS"].split(",") and "AGENTS" not in env


def test_every_box_uses_the_mailbox():
    start = claude.files()["start.sh"]
    assert f'{URL} \\\n  --header "Authorization: Bearer $TAHTA_KEY"' in start
    settings = tomllib.loads(one("ConfigMap", "box", "apps/production/ai-box/codex")["data"]["config.toml"])
    assert settings["mcp_servers"]["tahta"] == {"url": URL, "bearer_token_env_var": "TAHTA_KEY"}
    start = one("ConfigMap", "box", "apps/production/ai-box/antigravity")["data"]["start.sh"]
    assert f'--header "Authorization: Bearer $TAHTA_KEY" tahta \\\n    {URL}' in start
