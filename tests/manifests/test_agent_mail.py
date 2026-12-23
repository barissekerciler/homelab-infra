"""Agent Mail: only the two boxes and the Grok bot write, under their own names; people read behind the GitHub sign-in."""

import tomllib

import test_claude_code as claude
from private_values import home, oauth2_proxy_url


APP = "apps/production/agent-mail"
URL = "http://agent-mail.agent-mail.svc.cluster.local:8765/mcp/"


def one(kind, name, path=APP):
    [row] = [row for row in claude.build(path) if row["kind"] == kind and row["metadata"]["name"] == name]
    return row


def namespace(name):
    return {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": name}}}


def test_only_the_agents_reach_mcp_and_only_traefik_the_web():
    spec = one("NetworkPolicy", "agent-mail")["spec"]
    assert spec["podSelector"] == {} and spec["policyTypes"] == ["Ingress", "Egress"]
    mcp, web = spec["ingress"]
    assert mcp == {"from": [
        *(namespace(box) | {"podSelector": {"matchLabels": {"app": box}}} for box in ("claude-code", "codex")),
        namespace("grok-bot")], "ports": [{"protocol": "TCP", "port": 8765}]}
    assert web == {"from": [namespace("traefik")], "ports": [{"protocol": "TCP", "port": 8080}]}


def test_the_server_reaches_only_postgresql_and_dns():
    postgres, dns = one("NetworkPolicy", "agent-mail")["spec"]["egress"]
    assert postgres == {"to": [namespace("postgresql")], "ports": [{"protocol": "TCP", "port": 5432}]}
    assert dns == claude.DNS


def key_of(space):
    return {"secretKeyRef": {"name": f"agent-mailbox-key-{space}", "key": "SPACE_KEY"}}


def test_a_key_decides_the_name_and_a_box_has_only_its_own():
    [container] = one("Deployment", "agent-mail")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value", row.get("valueFrom")) for row in container["env"]}
    assert env["SPACE_KEYS"] == "claude=$(CLAUDE_KEY),codex=$(CODEX_KEY),grok=$(GROK_KEY)"
    assert "SPACES" not in env
    for space in ("claude", "codex", "grok"):
        assert env[f"{space.upper()}_KEY"] == key_of(space)
    for box, space in (("claude-code", "claude"), ("codex", "codex")):
        path = f"apps/production/{box}"
        [container] = one("Deployment", box, path)["spec"]["template"]["spec"]["containers"]
        assert {"name": "AGENT_MAIL_KEY", "valueFrom": key_of(space)} in container["env"]
        assert [row["metadata"]["name"] for row in claude.build(path) if row["kind"] == "ExternalSecret"
                and row["metadata"]["name"].startswith("agent-mailbox")] == [f"agent-mailbox-key-{space}"]


def test_every_session_starts_with_the_page_from_git():
    pod = one("Deployment", "agent-mail")["spec"]["template"]["spec"]
    [container], [volume] = pod["containers"], pod["volumes"]
    assert {"name": "LIBRARY_DIR", "value": "/library"} in container["env"]
    assert container["volumeMounts"] == [{"name": volume["name"], "mountPath": "/library", "readOnly": True}]
    [item] = volume["configMap"]["items"]
    assert item["path"] == "general/start.md"
    assert one("ConfigMap", volume["configMap"]["name"])["data"][item["key"]].startswith("# ")


def test_no_agent_has_rights_in_the_namespace():
    assert not [row for row in claude.build(APP) if row["kind"] == "RoleBinding"]


def test_people_only_read_and_sign_in_first():
    route = one("IngressRoute", "agent-mail")["spec"]
    assert route["entryPoints"] == ["websecure"]
    [rule] = route["routes"]
    assert rule["match"] == f"Host(`{home('agent-mail')}`) && Method(`GET`)"
    assert rule["middlewares"][0] == {"name": "agent-mail-auth"}
    assert rule["services"] == [{"name": "agent-mail", "port": 8080}]
    assert one("Middleware", "agent-mail-auth")["spec"]["forwardAuth"]["address"] == oauth2_proxy_url()


def test_both_boxes_use_the_mailbox():
    start = one("ConfigMap", "claude-code-box", claude.APP)["data"]["start.sh"]
    assert f'{URL} \\\n  --header "Authorization: Bearer $AGENT_MAIL_KEY"' in start
    settings = tomllib.loads(one("ConfigMap", "codex-box", "apps/production/codex")["data"]["config.toml"])
    assert settings["mcp_servers"]["agent_mail"] == {"url": URL, "bearer_token_env_var": "AGENT_MAIL_KEY"}
