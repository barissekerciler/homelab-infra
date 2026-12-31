"""Keycloak: its own chart's operator, the main PostgreSQL cluster, and a realm nobody signs up to."""

import json

from flux_build import find, rendered, resource

APP = "apps/production"


def test_the_operator_watches_only_its_own_namespace():
    release = find("infrastructure", "HelmRelease", "keycloak-operator")
    namespaces = {key: value for key, value in release["spec"]["values"]["operator"]["envs"].items()
                  if key.endswith("_NAMESPACES")}
    # One per controller; a controller left out watches every namespace and reads its Secrets.
    assert {key.split("_")[-2] for key in namespaces} == {
        "KEYCLOAKCONTROLLER", "KEYCLOAKREALMIMPORTCONTROLLER",
        "KEYCLOAKOIDCCLIENTCONTROLLER", "KEYCLOAKSAMLCLIENTCONTROLLER"}
    assert set(namespaces.values()) == {release["metadata"]["namespace"]}
    assert find(APP, "Keycloak", "keycloak")["metadata"]["namespace"] == release["metadata"]["namespace"]


def test_the_server_uses_the_main_database_and_a_few_connections():
    db = find(APP, "Keycloak", "keycloak")["spec"]["db"]
    database = find(APP, "Database", "keycloak")["spec"]
    assert db["host"] == "postgres-rw.postgresql.svc.cluster.local"
    assert (db["database"], database["cluster"]["name"]) == (database["name"], "postgres")
    secret = resource(rendered(APP), "ExternalSecret", "keycloak-db", "keycloak")
    assert secret["spec"]["target"]["template"]["data"] == {"username": database["owner"]}
    assert db["poolMaxSize"] <= 20


def test_only_traefik_and_its_own_namespace_reach_the_server():
    # It believes the X-Forwarded headers, so nobody else may send them.
    spec = find(APP, "Keycloak", "keycloak")["spec"]
    assert spec["proxy"]["headers"] == "xforwarded"
    assert spec["networkPolicy"]["enabled"] is True
    traefik = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}
    assert spec["networkPolicy"]["http"] == [traefik, {"podSelector": {}}]
    assert spec["networkPolicy"]["management"] == [{"podSelector": {}}]
    assert spec["ingress"]["enabled"] is False
    hosts = {f"https://{rule['host']}" for rule in find(APP, "Ingress", "keycloak")["spec"]["rules"]}
    assert hosts == {spec["hostname"]["hostname"], spec["hostname"]["admin"]}


def test_the_realm_has_one_user_who_must_choose_a_password():
    realm = find(APP, "KeycloakRealmImport", "home")["spec"]["realm"]
    assert realm["registrationAllowed"] is False
    assert realm["bruteForceProtected"] is True
    [user] = realm["users"]
    assert user["credentials"] == [{"type": "password", "value": "${FIRST_PASSWORD}"}]
    # The import ignores `temporary: true` on a password.
    assert user["requiredActions"] == ["UPDATE_PASSWORD"]
    assert "email" not in json.dumps(user)
    # Without it the operator's clients never see the role.
    [mapping] = realm["scopeMappings"]
    assert mapping["clientScope"] == "roles"
    assert set(mapping["roles"]) == {"admin", f"default-roles-{realm['realm']}"}


def test_the_shared_sign_in_has_its_client():
    row = find(APP, "KeycloakOIDCClient", "oauth2-proxy")
    client = row["spec"]
    assert client["realm"] == find(APP, "KeycloakRealmImport", "home")["spec"]["realm"]["realm"]
    # Its realm is immutable; without this a new one stops the whole Flux Kustomization.
    assert row["metadata"]["annotations"]["kustomize.toolkit.fluxcd.io/force"] == "enabled"
    [host] = find("infrastructure", "HelmRelease", "oauth2-proxy")["spec"]["values"]["ingress"]["hosts"]
    assert client["client"]["redirectUris"] == [f"https://{host}/oauth2/callback"]
    assert client["client"]["loginFlows"] == ["STANDARD"]
    reference = client["client"]["auth"]["secretRef"]
    secret = find(APP, "ExternalSecret", reference["name"])["spec"]
    # The operator ignores a Secret without the label.
    assert secret["target"]["template"]["metadata"]["labels"] == {"operator.keycloak.org/kind": "KeycloakOIDCClient"}
    assert [item["secretKey"] for item in secret["data"]] == [reference["key"]]
