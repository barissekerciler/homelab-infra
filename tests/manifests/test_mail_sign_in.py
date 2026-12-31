"""Mailu's admin UI and Roundcube sign people in with Keycloak, through the shared sign-in."""

import re

import yaml

from flux_build import ROOT, rendered, resource
from private_values import oauth2_proxy_url

MAIL = "apps/production/mail"
NAME = "X-Auth-Request-Preferred-Username"


def find(kind, name, path=MAIL):
    return resource(rendered(path), kind, name)


def sign_in():
    return find("ExternalSecret", "mailu-agent")["spec"]["target"]["template"]["data"]["sign-in.conf"]


def location(path):
    return re.search(rf"location = {path} {{\n(.*?)\n}}", sign_in(), re.S).group(1)


def values():
    return find("HelmRelease", "mailu")["spec"]["values"]


def test_front_hears_the_name_only_from_the_shared_sign_in():
    # Traefik replaces a listed header, so a browser cannot send its own.
    assert find("Middleware", "mailu-auth")["spec"] == {"forwardAuth": {
        "address": oauth2_proxy_url(), "authResponseHeaders": [NAME]}}
    to_front = {}
    for row in rendered(MAIL):
        if row["kind"] != "Ingress":
            continue
        for rule in row["spec"]["rules"]:
            for path in rule["http"]["paths"]:
                if path["backend"]["service"]["name"] == "mailu-front":
                    to_front[path["path"]] = row["metadata"]["annotations"].get(
                        "traefik.ingress.kubernetes.io/router.middlewares")
    assert to_front == {path: "mail-mailu-auth@kubernetescrd" for path in ("/admin", "/sso/", "/static/")}
    # Nobody else reaches its port 80.
    web = [peer for policy in rendered(MAIL) if policy["kind"] == "NetworkPolicy"
           for rule in policy["spec"].get("ingress", []) if {"protocol": "TCP", "port": 80} in rule.get("ports", [])
           for peer in rule["from"]]
    assert web == [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]


def test_only_the_owners_name_opens_the_mailbox():
    realm = find("KeycloakRealmImport", "home", "apps/production/keycloak")["spec"]["realm"]
    [owner] = [user["username"] for user in realm["users"]]
    variable = "$http_" + NAME.lower().replace("-", "_")
    assert f'if ({variable} = "{owner}") {{\n  set $mailbox "{{{{ .recipient }}}}";\n}}' in sign_in()
    assert sign_in().count("set $mailbox") == 2 and 'set $mailbox "";' in sign_in()
    # front hands on what a browser sends, unless the location sets the header itself.
    assert "proxy_set_header X-Auth-Email $mailbox;" in location("/sso/login")
    assert "proxyAuth" in values() and "header" not in values()["proxyAuth"]
    assert not values()["proxyAuth"].get("create")


def test_helm_leaves_the_nginx_file_as_it_is():
    # targetPath reads the value like --set, where both have a meaning.
    assert not set(",\\") & set(sign_in())
    assert {"kind": "Secret", "name": "mailu-agent", "valuesKey": "sign-in.conf",
            "targetPath": r"front.overrides.sign-in\.conf"} in find("HelmRelease", "mailu")["spec"]["valuesFrom"]


def test_roundcube_signs_in_with_the_token_on_the_ports_that_take_it():
    assert "auth_request /internal/auth/user;" in location("/sso/webmail")
    service = find("Service", "roundcube")
    assert f"{service['metadata']['name']}.mail.svc.cluster.local:{service['spec']['ports'][0]['port']}" \
        in location("/sso/webmail")
    [plugin] = [row["data"] for row in rendered(MAIL)
                if row["kind"] == "ConfigMap" and "keycloak.php" in row["data"]]
    ports = {int(port) for port in re.findall(r"tls://mailu-front:(\d+)", plugin["keycloak.php"])}
    assert ports == {10025, 10143, 14190}
    [admitted] = [rule for rule in find("NetworkPolicy", "mailu-front")["spec"]["ingress"]
                  if rule["from"] == [{"podSelector": {"matchLabels": {"app": "roundcube"}}}]]
    assert ports <= {port["port"] for port in admitted["ports"]}
    assert "'href' => '/sso/webmail'" in plugin["keycloak.php"]


def test_the_session_lasts_as_long_as_the_shared_sign_in():
    release = yaml.safe_load(
        (ROOT / "infrastructure/oauth2-proxy/home-bariss-dev/release.yaml").read_text(encoding="utf-8"))
    hours = re.search(r'cookie_expire = "(\d+)h0m0s"', release["spec"]["values"]["config"]["configFile"]).group(1)
    assert values()["sessionTimeout"] == int(hours) * 3600
