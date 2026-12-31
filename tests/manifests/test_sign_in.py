"""Every admin page, and Vikunja's button for Keycloak, has a sign-in of its own: one oauth2-proxy and one client in Keycloak per app."""

import json
import re

import pytest

from flux_build import rendered, resource
from test_components import flux_rows
from test_home_sign_in import config_lines, oauth2_proxy

PROD = "apps/production"
NAMESPACE = "sign-in"
MIDDLEWARES = "traefik.ingress.kubernetes.io/router.middlewares"
# The host of each page; its proxy is <app>-sign-in.
APPS = {"frigate": "cam", "goldilocks": "goldilocks", "jenkins": "jenkins", "openbao": "openbao",
        "t3-code-browser": "t3-code-browser", "umami": "umami", "vikunja": "vik"}


def host(app):
    return f"{APPS[app]}.home.bariss.dev"


def release(app):
    return resource(rendered(PROD), "HelmRelease", f"{app}-sign-in", NAMESPACE)


def values(app):
    return release(app)["spec"]["values"]


def client(app):
    return resource(rendered(PROD), "KeycloakOIDCClient", f"{app}-sign-in", "keycloak")


def routes(node):
    """The hosts behind each middleware: from Ingress and IngressRoute objects and from the `ingress` values of a chart."""
    if isinstance(node, list):
        for item in node:
            yield from routes(item)
    if not isinstance(node, dict):
        return
    if node.get("kind") == "Ingress":
        names = (node["metadata"].get("annotations") or {}).get(MIDDLEWARES, "")
        yield from ((name, rule["host"]) for name in names.split(",") for rule in node["spec"]["rules"])
    elif node.get("kind") == "IngressRoute":
        yield from ((f"{item.get('namespace', node['metadata']['namespace'])}-{item['name']}", page)
                    for route in node["spec"]["routes"] for item in route.get("middlewares", [])
                    for page in re.findall(r"Host\(`([^`]+)`\)", route["match"]))
    elif MIDDLEWARES in (node.get("annotations") or {}):
        hosts = node.get("hosts") or [node["hostName"]]
        yield from ((name, item["host"] if isinstance(item, dict) else item)
                    for name in node["annotations"][MIDDLEWARES].split(",") for item in hosts)
    else:
        for value in node.values():
            yield from routes(value)


def test_every_app_here_has_a_proxy_and_no_other_does():
    names = {row["metadata"]["name"] for row in rendered(PROD)
             if row["kind"] == "HelmRelease" and row["metadata"]["namespace"] == NAMESPACE}
    assert names == {f"{app}-sign-in" for app in APPS}


def test_every_page_asks_the_proxy_on_its_own_host():
    # A proxy sets its cookie and takes Keycloak's answer on its own host only: with another
    # app's proxy in front, nobody could sign in.
    behind = {}
    for name, page in routes(flux_rows()):
        behind.setdefault(name.removesuffix("@kubernetescrd"), set()).add(page)
    asked = {}
    for row in flux_rows():
        if row["kind"] == "Middleware" and "forwardAuth" in row["spec"]:
            meta = row["metadata"]
            asked[row["spec"]["forwardAuth"]["address"]] = behind[f"{meta['namespace']}-{meta['name']}"]
    asked.pop(f"http://oauth2-proxy.{oauth2_proxy()['metadata']['namespace']}.svc.cluster.local/")
    assert asked == {f"http://{app}-sign-in.{NAMESPACE}.svc.cluster.local/": {host(app)} for app in APPS}


@pytest.mark.parametrize("app", APPS)
def test_the_cookie_stays_with_the_one_host(app):
    config = config_lines(release(app))
    assert config["cookie_name"].strip('"').startswith("__Host-")
    # Browsers refuse the prefix with a domain, another path or without Secure.
    flags = {key.replace("-", "_") for key in values(app)["extraArgs"]}
    assert not {"cookie_domains", "cookie_domain", "cookie_path", "cookie_secure", "cookie_httponly"} & {*config, *flags}
    # The app gets the cookie too.
    assert config["session_cookie_minimal"] == "true"
    assert values(app)["extraArgs"]["whitelist-domain"] == host(app)


@pytest.mark.parametrize("app", APPS)
def test_only_people_with_the_role_admin_get_in(app):
    config, shared = config_lines(release(app)), config_lines(oauth2_proxy())
    assert json.loads(config["allowed_roles"]) == ["admin"]
    assert not [key for key in {*config, *values(app)["extraArgs"]} if re.match("skip.(auth|jwt)", key)]
    # test_home_sign_in.py holds these against the realm in Git.
    for key in ("provider", "oidc_issuer_url", "skip_oidc_discovery", "login_url", "redeem_url", "oidc_jwks_url",
                "code_challenge_method", "oidc_email_claim", "email_domains", "upstreams", "reverse_proxy",
                "set_xauthrequest"):
        assert config[key] == shared[key], key


@pytest.mark.parametrize("app", APPS)
def test_keycloak_sends_people_back_to_the_page(app):
    row, ingress = client(app), values(app)["ingress"]
    callback = f"https://{host(app)}/oauth2/callback"
    assert row["spec"]["client"]["redirectUris"] == [callback]
    assert row["spec"]["client"]["appUrl"] == f"https://{host(app)}"
    assert row["spec"]["client"]["loginFlows"] == ["STANDARD"]
    assert row["spec"]["realm"] == "homelab"
    # Its realm is immutable; without this a new one stops the whole Flux Kustomization.
    assert row["metadata"]["annotations"]["kustomize.toolkit.fluxcd.io/force"] == "enabled"
    assert values(app)["extraArgs"]["redirect-url"] == callback
    assert values(app)["extraArgs"]["client-id"] == row["metadata"]["name"]
    assert (ingress["hosts"], ingress["path"]) == ([host(app)], "/oauth2/")
    assert ingress["annotations"]["traefik.ingress.kubernetes.io/router.entrypoints"] == "websecure"
    assert values(app)["fullnameOverride"] == f"{app}-sign-in"


@pytest.mark.parametrize("app", APPS)
def test_every_proxy_has_secrets_of_its_own(app):
    name = f"keycloak-{app}-sign-in"
    key = f"postgresql/{name}"
    push = resource(rendered(PROD), "PushSecret", name, "postgresql")["spec"]
    # Written once; a later sync never replaces the one in use.
    assert push["updatePolicy"] == "IfNotExists"
    assert [item["match"]["remoteRef"] for item in push["data"]] == [{"remoteKey": key, "property": "client-secret"}]
    mine = resource(rendered(PROD), "ExternalSecret", name, NAMESPACE)["spec"]
    keycloaks = resource(rendered(PROD), "ExternalSecret", name, "keycloak")["spec"]
    assert mine["data"] == keycloaks["data"] == [
        {"secretKey": "client-secret", "remoteRef": {"key": key, "property": "client-secret"}}]
    # The operator ignores a Secret without the label.
    assert keycloaks["target"]["template"]["metadata"]["labels"] == {
        "operator.keycloak.org/kind": "KeycloakOIDCClient"}
    assert client(app)["spec"]["client"]["auth"] == {
        "method": "client-secret", "secretRef": {"name": name, "key": "client-secret"}}
    config = values(app)["config"]
    assert config["existingSecret"] == name
    # The cookie's key comes from this app's secret, so no two proxies accept the same cookie.
    template = mine["target"]["template"]["data"]
    assert set(config["requiredSecretKeys"]) == {"client-secret", *template} == {"client-secret", "cookie-secret"}
    assert '(index . "client-secret") | sha256sum | trunc 32' in template["cookie-secret"]
