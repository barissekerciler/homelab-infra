"""Mailu's admin UI and Roundcube sign people in with Keycloak, through a proxy of their own."""

import json
import re

from flux_build import rendered, resource
from test_home_sign_in import config_lines, oauth2_proxy

MAIL = "apps/production/mail"
HOST = "mail.home.bariss.dev"
TRAEFIK = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}
PROXY = {"podSelector": {"matchLabels": {"app.kubernetes.io/instance": "mail-sign-in"}}}


def find(kind, name, path=MAIL):
    return resource(rendered(path), kind, name)


def sign_in():
    return find("ExternalSecret", "mailu-agent")["spec"]["target"]["template"]["data"]["sign-in.conf"]


def location(path):
    return re.search(rf"location = {path} {{\n(.*?)\n}}", sign_in(), re.S).group(1)


def values():
    return find("HelmRelease", "mailu")["spec"]["values"]


def proxy():
    return config_lines(find("HelmRelease", "mail-sign-in"))


def peers_on(port):
    """Who NetworkPolicies let reach this port of a pod in the namespace, Mailu's own pods aside."""
    return [peer for policy in rendered(MAIL) if policy["kind"] == "NetworkPolicy"
            for rule in policy["spec"].get("ingress", []) if {"protocol": "TCP", "port": port} in rule.get("ports", [])
            for peer in rule["from"]]


def test_no_other_host_gets_the_cookie_that_opens_the_mail():
    # The shared sign-in's cookie goes to every home host, also to one somebody took over.
    assert json.loads(config_lines(oauth2_proxy())["cookie_domains"]) == [".home.bariss.dev"]
    assert proxy()["cookie_name"].strip('"').startswith("__Host-")
    # Browsers refuse the prefix with a domain, another path or without Secure.
    assert not {"cookie_domains", "cookie_path", "cookie_secure", "cookie_httponly"} & set(proxy())
    assert not [row for row in rendered(MAIL) if row["kind"] == "Middleware" and "forwardAuth" in row["spec"]]


def test_the_proxy_is_the_only_way_to_mailus_pages():
    # Mailu believes whoever reaches front's port 80.
    backends = {}
    for row in rendered(MAIL):
        if row["kind"] == "Ingress":
            assert [rule["host"] for rule in row["spec"]["rules"]] == [HOST]
            backends |= {path["path"]: path["backend"]["service"]["name"] for path in row["spec"]["rules"][0]["http"]["paths"]}
    assert backends == {"/": "roundcube", **dict.fromkeys(("/oauth2/", "/admin", "/sso/", "/static/"), "mail-sign-in")}
    assert peers_on(80) == [PROXY]
    assert peers_on(4180) == [TRAEFIK]


def test_the_proxy_asks_like_the_shared_sign_in():
    shared, mine = config_lines(oauth2_proxy()), proxy()
    for key in ("provider", "oidc_issuer_url", "login_url", "redeem_url", "oidc_jwks_url", "code_challenge_method",
                "allowed_roles", "oidc_email_claim", "session_cookie_minimal", "reverse_proxy"):
        assert mine[key] == shared[key], key
    client = find("KeycloakOIDCClient", "mail", "apps/production/keycloak")["spec"]["client"]
    assert json.loads(f'[{mine["redirect_url"]}]') == client["redirectUris"] == [f"https://{HOST}/oauth2/callback"]
    assert mine["client_id"] == '"mail"'
    assert mine["upstreams"] == '[ "http://mailu-front.mail.svc.cluster.local/" ]'
    # It drops the name a browser sends, as long as nobody turns that off.
    assert mine["pass_user_headers"] == "true" and "skip_auth_strip_headers" not in mine
    assert not [key for key in mine if key.startswith(("skip_auth", "skip_jwt"))]


def test_only_the_owners_name_opens_the_mailbox():
    realm = find("KeycloakRealmImport", "home", "apps/production/keycloak")["spec"]["realm"]
    [owner] = [user["username"] for user in realm["users"]]
    assert f'if ($http_x_forwarded_preferred_username = "{owner}") {{\n  set $mailbox "{{{{ .recipient }}}}";\n}}' in sign_in()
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


def test_the_session_lasts_as_long_as_the_cookie():
    hours = re.fullmatch(r'"(\d+)h0m0s"', proxy()["cookie_expire"]).group(1)
    assert values()["sessionTimeout"] == int(hours) * 3600
