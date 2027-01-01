"""Tahta: only the AI box and the Grok bot write, under their own names; people sign in to it with a password
or with Keycloak."""

import re

import test_ai_box as ai_box
from private_values import home, need


APP = "apps/production/tahta"
BOX = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "t3-code"}},
       "podSelector": {"matchLabels": {"app": "t3-code"}}}
URL = "http://tahta.tahta.svc.cluster.local:8765/mcp/"


def one(kind, name, path=APP):
    [row] = [row for row in ai_box.build(path) if row["kind"] == kind and row["metadata"]["name"] == name]
    return row


def namespace(name):
    return {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": name}}}


def test_only_the_agents_and_traefik_reach_the_server():
    spec = one("NetworkPolicy", "tahta")["spec"]
    assert spec["podSelector"] == {} and spec["policyTypes"] == ["Ingress", "Egress"]
    mcp, web = spec["ingress"]
    assert mcp == {"from": [BOX, namespace("grok-bot")], "ports": [{"protocol": "TCP", "port": 8765}]}
    assert web == {"from": [namespace("traefik")], "ports": [
        {"protocol": "TCP", "port": 8765}, {"protocol": "TCP", "port": 8080}]}


def test_the_server_reaches_only_postgresql_dns_keycloak_and_the_webhooks():
    postgres, dns, box, traefik, nodes, others = one("NetworkPolicy", "tahta")["spec"]["egress"]
    assert postgres == {"to": [namespace("postgresql")], "ports": [{"protocol": "TCP", "port": 5432}]}
    assert dns == ai_box.DNS
    assert box == {"to": [BOX], "ports": [{"protocol": "TCP", "port": 8787}]}
    # Keycloak's host: Traefik's pod on the own node, the nodes themselves otherwise.
    [pods] = traefik["to"]
    assert pods["namespaceSelector"] == namespace("traefik")["namespaceSelector"]
    assert traefik["ports"] == [{"protocol": "TCP", "port": 8443}]
    # The same nodes as for the box's browser.
    assert nodes == one("NetworkPolicy", "t3-code-browser-egress", ai_box.APP)["spec"]["egress"][-1]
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


def test_the_server_follows_only_this_public_repository():
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value") for row in container["env"]}
    assert env["REPOSITORIES"] == "barissekerciler/homelab-infra"
    assert "GITHUB_TOKEN_FILE" not in env


def test_people_make_every_key_and_the_box_has_only_its_agents_own():
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value", row.get("valueFrom")) for row in container["env"]}
    assert "AGENTS" not in env
    assert not [row for row in ai_box.build(APP) if row["metadata"]["name"].startswith("tahta-key")]
    [container] = ai_box.pod()["containers"]
    mine = {row["name"]: row["valueFrom"]["secretKeyRef"] for row in container["env"]
            if row["name"].startswith("TAHTA_KEY")}
    names = ("CLAUDE", "CODEX", "ANTIGRAVITY", "GROK", "OPENCODE")
    assert {name: (ref["name"], ref["key"]) for name, ref in mine.items()} == {
        f"TAHTA_KEY_{name}": ("tahta-key", name) for name in names}
    assert {(row["secretKey"], row["remoteRef"]["key"], row["remoteRef"]["property"])
            for row in one("ExternalSecret", "tahta-key", ai_box.APP)["spec"]["data"]} == {
        (name, "t3-code/tahta-key", name) for name in names}
    assert [row["metadata"]["name"] for row in ai_box.rendered() if row["kind"] == "ExternalSecret"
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
    assert not [row for row in ai_box.build(APP) if row["kind"] == "RoleBinding"]


def test_people_sign_in_to_the_server_itself():
    route = one("IngressRoute", "tahta")["spec"]
    assert route["entryPoints"] == ["websecure"]
    [_, rule] = route["routes"]
    assert re.fullmatch(r"Host\(`[a-z0-9.-]+`\)", rule["match"])
    assert "priority" not in rule
    assert rule["services"] == [{"name": "tahta", "port": 8080}]
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    # With AGENTS or USER_HEADER it would ask nobody for a password.
    assert not {"AGENTS", "USER_HEADER"} & {row["name"] for row in container["env"]}


def test_keycloak_is_a_way_in_beside_the_password():
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value", row.get("valueFrom")) for row in container["env"]}
    client = one("KeycloakOIDCClient", "tahta", "apps/production/keycloak")["spec"]
    assert env["OIDC_ISSUER"] == f"https://id.{need('DOMAIN')}/realms/{client['realm']}"
    assert env["OIDC_CLIENT_ID"] == "tahta"
    assert env["OIDC_CLIENT_SECRET"] == {"secretKeyRef": {"name": "keycloak-tahta", "key": "client-secret"}}
    # The address the server returns people to is part of its code.
    assert client["client"]["redirectUris"] == [f"https://{home('tahta')}/sign-in/openid/back"]
    # Whoever has this user name in Keycloak is the owner here.
    assert env["OWNER_LOGIN"] == "baris"
    # Without roles nobody but those an admin added gets in; "*" would let in every account.
    assert (env["OIDC_ADMIN_ROLE"], env["OIDC_USER_ROLE"]) == ("admin", "user")
    assert set(client["client"]["roles"]) == {"admin", "user"}


def test_no_browser_says_who_came():
    """The server before this one, which a rollout or a revert leaves running, believes the header."""
    [_, rule] = one("IngressRoute", "tahta")["spec"]["routes"]
    assert rule["middlewares"] == [{"name": "tahta-drop-user"}]
    # Traefik takes a header out whose value is empty.
    assert one("Middleware", "tahta-drop-user")["spec"] == {
        "headers": {"customRequestHeaders": {"X-Auth-Request-User": ""}}}


def test_an_agent_has_one_name_in_all_its_places():
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value") for row in container["env"]}
    same = [re.fullmatch(r"([a-z0-9-]+)=([a-z0-9-]+):([a-z0-9-]+)", part.strip()) for part in env["SAME_AGENTS"].split(",")]
    assert all(same)
    old, new, places = zip(*(row.groups() for row in same))
    assert len(set(old)) == len(old) and not set(old) & set(new)
    assert len(set(zip(new, places))) == len(same)
    # The Grok bot is no agent of T3 Code: its name stays its own.
    assert "grok" not in old + new and re.fullmatch(r"[a-z0-9-]+", env["OWNER"])


def test_agents_outside_the_cluster_need_only_a_key():
    [rule, _] = one("IngressRoute", "tahta")["spec"]["routes"]
    assert rule["match"].partition(" && ")[2] == (
        "(Path(`/mcp`) || Path(`/mcp/`) || Path(`/waiting`)"
        " || (PathPrefix(`/shared/`) && (Method(`GET`) || Method(`PUT`))))")
    assert rule["priority"] == 1000
    assert rule["middlewares"] == [{"name": "tahta-strip-cookie"}]
    assert rule["services"] == [{"name": "tahta", "port": 8765}]
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value") for row in container["env"]}
    assert "AGENTS" not in env


def test_both_routes_and_the_server_take_only_tahtas_host():
    [host] = {rule["match"].partition(" && ")[0] for rule in one("IngressRoute", "tahta")["spec"]["routes"]}
    assert re.fullmatch(r"Host\(`[a-z0-9.-]+`\)", host)
    name = host.removeprefix("Host(`").removesuffix("`)")
    [container] = one("Deployment", "tahta")["spec"]["template"]["spec"]["containers"]
    env = {row["name"]: row.get("value") for row in container["env"]}
    assert name in env["ALLOWED_HOSTS"].split(",")
    assert name == home("tahta")
