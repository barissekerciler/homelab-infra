"""Each app's database: the Database in Git, and the role and password that the
shared component (apps/base/postgresql/database) derives from it."""

import os
from pathlib import Path
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPONENT = "apps/base/postgresql/database"
DATABASES = "apps/production/postgresql/databases"
APPS = ["immich", "keycloak", "mailu", "nextcloud", "roundcube", "tahta", "umami", "vikunja"]
# What an app's Database has beside its cluster, name and owner.
EXTRAS = {
    # The superuser creates them: Immich's role may not.
    "immich": {"extensions": [{"name": name, "schema": "public"} for name in (
        "vector", "vchord", "cube", "earthdistance", "pg_trgm", "unaccent", "uuid-ossp")]},
    "tahta": {"permissions": {"connect": [{"name": "tahta_web"}]}},
}


def build(path):
    result = subprocess.run(["kustomize", "build", str(path)], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", timeout=120, check=True)
    rows = [row for row in yaml.safe_load_all(result.stdout) if row]
    objects = {(row["kind"], row["metadata"]["name"]): row for row in rows}
    assert len(objects) == len(rows)
    return objects


def expect(api, kind, name, namespace, spec):
    metadata = {"name": name, **({"namespace": namespace} if namespace else {})}
    return {(kind, name): {"apiVersion": api, "kind": kind, "metadata": metadata, "spec": spec}}


def pushed(name, namespace, prop="password"):
    return expect("external-secrets.io/v1alpha1", "PushSecret", name, namespace, {
        "refreshInterval": "1h",
        # Written once and never deleted: the apps use this password.
        "updatePolicy": "IfNotExists",
        "deletionPolicy": "None",
        "secretStoreRefs": [{"kind": "SecretStore", "name": "openbao-passwords"}],
        "selector": {"generatorRef": {"apiVersion": "generators.external-secrets.io/v1alpha1",
                                      "kind": "Password", "name": "role-password"}},
        "data": [{"match": {"secretKey": "password",
                            "remoteRef": {"remoteKey": f"postgresql/{name}", "property": prop}}}],
    })


def role(name, owner, namespace, cluster="postgres"):
    """A DatabaseRole, its generated password and the Secret CloudNativePG reads."""
    secret = f"{name}-db"
    return {
        **expect("postgresql.cnpg.io/v1", "DatabaseRole", name, namespace, {
            "cluster": {"name": cluster}, "name": owner, "login": True, "passwordSecret": {"name": secret}}),
        **pushed(secret, namespace),
        **expect("external-secrets.io/v1", "ExternalSecret", secret, namespace, {
            "refreshInterval": "10m",
            "secretStoreRef": {"kind": "ClusterSecretStore", "name": "openbao"},
            "target": {"name": secret, "template": {
                "type": "kubernetes.io/basic-auth", "mergePolicy": "Merge",
                "metadata": {"labels": {"cnpg.io/reload": "true"}}, "data": {"username": owner}}},
            "data": [{"secretKey": "password",
                      "remoteRef": {"key": f"postgresql/{secret}", "property": "password"}}],
        }),
    }


def test_every_app_has_its_database_role_and_password():
    expected = {}
    for app in APPS:
        expected |= expect("postgresql.cnpg.io/v1", "Database", app, "postgresql", {
            "cluster": {"name": "postgres"}, "name": app, "owner": app, **EXTRAS.get(app, {})})
        expected |= role(app, app, "postgresql")
    # Tahta's web page reads as a role of its own; its signing key is generated here too.
    expected |= role("tahta-web", "tahta_web", "postgresql")
    expected |= pushed("tahta-signing-key", "postgresql", "SIGNING_KEY")
    # Keycloak's: the operator's account, the first user's password, the clients.
    expected |= pushed("keycloak-admin", "postgresql", "client-secret")
    expected |= pushed("keycloak-first-password", "postgresql")
    for client in ("oauth2-proxy", "grafana", "vikunja", "immich", "nextcloud", "jenkins", "openbao", "tahta", "mail"):
        expected |= pushed(f"keycloak-{client}", "postgresql", "client-secret")
    assert build(DATABASES) == expected


@pytest.mark.parametrize("app", APPS)
def test_every_app_uses_the_shared_component(app):
    overlay = yaml.safe_load((ROOT / DATABASES / app / "kustomization.yaml").read_text(encoding="utf-8"))
    [component] = overlay["components"]
    assert (ROOT / DATABASES / app / component).resolve() == ROOT / COMPONENT


def test_the_database_names_its_role_and_password(tmp_path):
    # A Kubernetes name has no underscore, a PostgreSQL name may; and the pantry.
    [database] = expect("postgresql.cnpg.io/v1", "Database", "my-app", None, {
        "cluster": {"name": "postgres-pantry"}, "name": "my_data", "owner": "my_app"}).values()
    (tmp_path / "database.yaml").write_text(yaml.safe_dump(database), encoding="utf-8")
    (tmp_path / "kustomization.yaml").write_text(yaml.safe_dump({
        "resources": ["database.yaml"],
        "components": [os.path.relpath(ROOT / COMPONENT, tmp_path.resolve())]}), encoding="utf-8")
    assert build(tmp_path) == {("Database", "my-app"): database,
                               **role("my-app", "my_app", None, "postgres-pantry")}


def test_the_shared_flux_root_has_no_databases():
    # `postgresql` runs before `prod`; a role there would belong to both.
    assert not {kind for kind, _ in build("apps/base/postgresql")} & {"Database", "DatabaseRole"}
