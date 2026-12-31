"""The apps that sign people in with Keycloak themselves: one client each, its secret generated."""

import os
import re
import subprocess
from urllib.parse import urlsplit

import pytest
import yaml

from flux_build import rendered

APP = "apps/production"
ISSUER = "https://id.bariss.dev/realms/homelab"
# The app and its namespace. OpenBao's side is set by hand (its README), Jenkins' is in
# test_jenkins_ci.py and Tahta's in test_tahta.py.
IN_GIT = ["vikunja", "immich", "nextcloud", "tahta"]
CLIENTS = [*IN_GIT, "jenkins", "openbao"]


def find(kind, name, namespace):
    rows = [row for row in rendered(APP) if row["kind"] == kind and row["metadata"]["name"] == name
            and row["metadata"].get("namespace") == namespace]
    assert len(rows) == 1, f"expected one {kind}/{namespace}/{name}, found {len(rows)}"
    return rows[0]


def values(app):
    return find("HelmRelease", app, app)["spec"]["values"]


def client(app):
    return find("KeycloakOIDCClient", app, "keycloak")["spec"]["client"]


def test_the_issuer_is_the_running_realm():
    server = find("Keycloak", "keycloak", "keycloak")["spec"]["hostname"]["hostname"]
    realm = find("KeycloakRealmImport", "home", "keycloak")["spec"]["realm"]["realm"]
    assert ISSUER == f"{server}/realms/{realm}"
    host = urlsplit(server).hostname
    ingress = find("Ingress", "keycloak", "keycloak")
    assert host in [rule["host"] for rule in ingress["spec"]["rules"]]
    # Only over HTTPS: the Cloudflare tunnel hands its hosts to the entry point web.
    assert ingress["metadata"]["annotations"]["traefik.ingress.kubernetes.io/router.entrypoints"] == "websecure"
    # Traefik's default certificate is a wildcard for home, which this name is not under.
    [certificate] = [row for row in rendered("infrastructure") if row["kind"] == "Certificate"
                     and row["metadata"]["name"] == "home-bariss-dev-wildcard"]
    assert host in certificate["spec"]["dnsNames"]


def test_the_admin_console_signs_in_on_its_own_host():
    admin = find("Keycloak", "keycloak", "keycloak")["spec"]["hostname"]["admin"]
    hosts = [rule["host"] for rule in find("Ingress", "keycloak", "keycloak")["spec"]["rules"]]
    assert urlsplit(admin).hostname in hosts
    # Without it the console asks for the realm master on the public host, which has none.
    [container] = find("Job", "keycloak-admin-host", "keycloak")["spec"]["template"]["spec"]["containers"]
    assert f"--set=attributes.frontendUrl={admin}" in container["command"]


@pytest.mark.parametrize("app", CLIENTS)
def test_every_app_has_a_client_with_a_generated_secret(app):
    row = find("KeycloakOIDCClient", app, "keycloak")
    # Its realm is immutable; without this a new one stops the whole Flux Kustomization.
    assert row["metadata"]["annotations"]["kustomize.toolkit.fluxcd.io/force"] == "enabled"
    assert row["spec"]["realm"] == "homelab"
    assert client(app)["enabled"] is True and client(app)["loginFlows"] == ["STANDARD"]
    assert client(app)["auth"] == {"method": "client-secret", "secretRef": {
        "name": f"keycloak-{app}", "key": "client-secret"}}
    secret = find("ExternalSecret", f"keycloak-{app}", "keycloak")["spec"]
    # The operator ignores a Secret without the label.
    assert secret["target"]["template"]["metadata"]["labels"] == {"operator.keycloak.org/kind": "KeycloakOIDCClient"}
    push = find("PushSecret", f"keycloak-{app}", "postgresql")["spec"]
    assert push["updatePolicy"] == "IfNotExists"
    assert [item["match"]["remoteRef"]["remoteKey"] for item in push["data"]] == [f"postgresql/keycloak-{app}"]
    if app in IN_GIT:
        assert find("ExternalSecret", f"keycloak-{app}", app)["spec"]["data"] == secret["data"]


@pytest.mark.parametrize("app", CLIENTS)
def test_keycloak_returns_people_only_to_the_apps_own_host(app):
    hosts = {rule["host"] for row in rendered(APP) if row["kind"] == "Ingress" and row["metadata"]["namespace"] == app
             for rule in row["spec"]["rules"]}
    url = urlsplit(client(app)["appUrl"])
    if app == "tahta":
        hosts = {rule["match"].split("`")[1] for rule in find("IngressRoute", app, app)["spec"]["routes"]}
    assert url.hostname in hosts or url.hostname in yaml.safe_dump(values(app))
    others = {"immich": ["app.immich:///oauth-callback"], "openbao": ["http://localhost:8250/oidc/callback"]}
    own = [uri for uri in client(app)["redirectUris"] if uri not in others.get(app, [])]
    assert own and all("*" not in uri and uri.startswith(f"https://{url.hostname}/") for uri in own)


def test_vikunja_asks_keycloak_and_keeps_its_own_sign_in():
    config = yaml.safe_load(values("vikunja")["vikunja"]["configMaps"]["config"]["data"]["config.yml"])
    assert config["auth"]["openid"]["enabled"] is True
    [(key, provider)] = config["auth"]["openid"]["providers"].items()
    assert (provider["authurl"], provider["clientid"]) == (ISSUER, "vikunja")
    # The key is part of the address Keycloak returns to.
    assert client("vikunja")["redirectUris"] == [f"{config['service']['publicurl']}auth/openid/{key}"]
    # A matching name or email address would open somebody's account.
    assert not {"emailfallback", "usernamefallback"} & set(provider)
    # The ConfigMap is no place for it.
    assert "clientsecret" not in provider
    env = values("vikunja")["vikunja"]["env"]
    assert env[f"VIKUNJA_AUTH_OPENID_PROVIDERS_{key.upper()}_CLIENTSECRET"] == {
        "valueFrom": {"secretKeyRef": {"name": "keycloak-vikunja", "key": "client-secret"}}}
    assert "local" not in config["auth"]


def test_vikunjas_keycloak_button_asks_for_the_role_admin():
    # Vikunja makes an account for whoever Keycloak signs in; no setting of its own stops that.
    [route] = find("IngressRoute", "vikunja-sign-in", "vikunja")["spec"]["routes"]
    host, pattern = re.fullmatch(r"Host\(`(.+)`\) && PathRegexp\(`(.+)`\)", route["match"]).groups()
    assert f"https://{host}" == client("vikunja")["appUrl"]
    assert [item["name"] for item in route["middlewares"]] == ["vikunja-auth"]
    for path in ("/auth/openid/keycloak", "/api/v1/auth/openid/keycloak/callback",
                 "/api/v2/auth/openid/keycloak/callback", "/api/v1/auth%2fopenid/keycloak/callback"):
        assert re.search(pattern, path), path
    # The password form, the phone app and CalDAV go on without it.
    for path in ("/", "/api/v1/login", "/api/v1/info", "/api/v1/user", "/dav/", "/.well-known/caldav"):
        assert not re.search(pattern, path), path
    # Before the chart's Ingress; Traefik ranks that by the length of its rule.
    assert route["priority"] > len(f"Host(`{host}`) && PathPrefix(`/`)")


def test_immich_asks_keycloak_and_makes_no_accounts():
    env = values("immich")["server"]["controllers"]["main"]["containers"]["main"]["env"]
    assert (env["IMMICH_CONFIG_OAUTH_ENABLED"], env["IMMICH_CONFIG_OAUTH_ISSUER_URL"],
            env["IMMICH_CONFIG_OAUTH_CLIENT_ID"]) == ("true", ISSUER, "immich")
    assert env["IMMICH_CONFIG_OAUTH_CLIENT_SECRET"] == {
        "valueFrom": {"secretKeyRef": {"name": "keycloak-immich", "key": "client-secret"}}}
    assert env["IMMICH_CONFIG_OAUTH_AUTO_REGISTER"] == "false"
    # Not everybody here has a Keycloak account: the password form stays.
    assert not any(name.startswith("IMMICH_CONFIG_PASSWORD_LOGIN") for name in env)
    assert "IMMICH_CONFIG_OAUTH_AUTO_LAUNCH" not in env


def hook():
    return values("nextcloud")["nextcloud"]["hooks"]["before-starting"]


def run_hook(tmp_path, failing=None):
    """Runs the hook with a php that writes its arguments down."""
    fake = tmp_path / "bin"
    fake.mkdir()
    script = '#!/bin/sh\n[ "$1" = -r ] && exit 0\nshift\necho "$@" >> "$CALLS"\n'
    script += f'case "$*" in *"{failing}"*) exit 1;; esac\n' if failing else ""
    (fake / "php").write_text(script, encoding="utf-8", newline="\n")
    (fake / "php").chmod(0o755)
    (tmp_path / "hook.sh").write_text(hook(), encoding="utf-8", newline="\n")
    env = os.environ | {"PATH": f"{fake}{os.pathsep}{os.environ['PATH']}", "CALLS": (tmp_path / "calls").as_posix()}
    result = subprocess.run(["sh", (tmp_path / "hook.sh").as_posix()], env=env, capture_output=True, text=True)
    return result, (tmp_path / "calls").read_text(encoding="utf-8").splitlines()


def test_nextcloud_signs_in_only_accounts_it_has(tmp_path):
    result, calls = run_hook(tmp_path)
    assert result.returncode == 0, result.stderr
    calls = [call.removeprefix("--no-ansi ") for call in calls]
    assert calls[0] == "app:enable user_oidc"
    assert "config:system:set user_oidc auto_provision --value=false --type=boolean" in calls
    # Keycloak has an address in the LAN, which Nextcloud refuses by default.
    assert "config:system:set allow_local_remote_servers --value=true --type=boolean" in calls
    provider = calls[-1]
    assert provider.startswith("user_oidc:provider Keycloak --clientid=nextcloud --clientsecret-env=KEYCLOAK_CLIENT_SECRET ")
    assert f"--discoveryuri={ISSUER}/.well-known/openid-configuration" in provider
    # The user ID is Keycloak's name as it is, not a hash of it.
    assert "--unique-uid=0" in provider and "--mapping-uid=preferred_username" in provider
    env = {row["name"]: row for row in values("nextcloud")["nextcloud"]["extraEnv"]}
    assert env["KEYCLOAK_CLIENT_SECRET"]["valueFrom"] == {
        "secretKeyRef": {"name": "keycloak-nextcloud", "key": "client-secret"}}
    # The password form stays for the people without a Keycloak account.
    assert "allow_multiple_user_backends" not in hook()


@pytest.mark.parametrize("failing", ["app:enable", "user_oidc:provider"])
def test_nextcloud_starts_without_keycloaks_button(tmp_path, failing):
    result, _ = run_hook(tmp_path, failing)
    assert result.returncode == 0
    assert "Keycloak" in result.stderr
