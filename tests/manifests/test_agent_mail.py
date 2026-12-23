"""Agent Mail: only the two boxes and the Grok bot write, people read behind the GitHub sign-in, nothing goes out."""

import tomllib

import test_claude_code as claude
from private_values import home, oauth2_proxy_url


APP = "apps/production/agent-mail"
URL = "http://agent-mail.agent-mail.svc.cluster.local:8765/mcp/"


def one(kind, name, path=APP):
    [row] = [row for row in claude.build(path) if row["kind"] == kind and row["metadata"]["name"] == name]
    return row


def test_only_the_agents_and_traefik_connect_and_nothing_leaves():
    spec = one("NetworkPolicy", "agent-mail")["spec"]
    assert spec["podSelector"] == {} and spec["policyTypes"] == ["Ingress", "Egress"]
    assert "egress" not in spec
    [rule] = spec["ingress"]
    assert rule["ports"] == [{"protocol": "TCP", "port": 8765}]
    assert rule["from"] == [
        *({"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": box}},
           "podSelector": {"matchLabels": {"app": box}}} for box in ("claude-code", "codex")),
        *({"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": name}}}
          for name in ("grok-bot", "traefik"))]


def test_no_agent_has_rights_in_the_namespace():
    assert not [row for row in claude.build(APP) if row["kind"] == "RoleBinding"]


def test_people_only_read_and_sign_in_first():
    route = one("IngressRoute", "agent-mail")["spec"]
    assert route["entryPoints"] == ["websecure"]
    for rule in route["routes"]:
        assert rule["match"].startswith(f"Host(`{home('agent-mail')}`) && ")
        assert rule["match"].count("Method(") == 1 and "Method(`GET`)" in rule["match"]
        assert "||" not in rule["match"]
        assert rule["middlewares"][0] == {"name": "agent-mail-auth"}
    assert [rule["match"].split(" && ")[1] for rule in route["routes"]] == ["Path(`/`)", "PathPrefix(`/mail`)"]
    assert one("Middleware", "agent-mail-auth")["spec"]["forwardAuth"]["address"] == oauth2_proxy_url()


def test_both_boxes_use_the_mailbox():
    start = one("ConfigMap", "claude-code-box", claude.APP)["data"]["start.sh"]
    assert URL in start
    settings = tomllib.loads(one("ConfigMap", "codex-box", "apps/production/codex")["data"]["config.toml"])
    assert settings["mcp_servers"]["agent_mail"] == {"url": URL}
