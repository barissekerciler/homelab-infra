"""Secrets come from OpenBao through ExternalSecrets; SOPS is left only for bootstrap."""

from functools import lru_cache
from pathlib import Path
import re

import pytest
import yaml

from flux_build import PATHS, rendered
from test_image_automation import tracked

ROOT = Path(__file__).resolve().parents[2]
# OpenBao's iSCSI volume needs democratic-csi first, so its driver configs
# cannot come from OpenBao and its path renders plain Secrets. The Talos bundle
# is in Bitwarden (talos/README.md).
ACTIVE = [path for path in PATHS if path != "infrastructure/democratic-csi"]
SOPS_FILES = {
    "infrastructure/democratic-csi/iscsi/driver-config-secret.yaml",
    "infrastructure/democratic-csi/nfs/driver-config-secret.yaml",
}
# One credential that many namespaces read keeps one OpenBao value.
SHARED_KEYS = {
    "ghcr-pull": "shared/ghcr-pull",
    # A SeaweedFS bucket key: the bucket's one consumer here, and SeaweedFS's
    # identities file on the NAS (truenas/apps/seaweedfs/config.py).
    "openbao-snapshots-s3": "shared/openbao-snapshots-s3",
    "cnpg-backups-s3": "shared/cnpg-backups-s3",
    # Generated beside the role passwords.
    "tahta-signing-key": "postgresql/tahta-signing-key",
    "keycloak-admin": "postgresql/keycloak-admin",
    "keycloak-first-password": "postgresql/keycloak-first-password",
    "keycloak-oauth2-proxy": "postgresql/keycloak-oauth2-proxy",
    "keycloak-grafana": "postgresql/keycloak-grafana",
    "keycloak-vikunja": "postgresql/keycloak-vikunja",
    "keycloak-immich": "postgresql/keycloak-immich",
    "keycloak-nextcloud": "postgresql/keycloak-nextcloud",
    "keycloak-jenkins": "postgresql/keycloak-jenkins",
    "keycloak-openbao": "postgresql/keycloak-openbao",
    "keycloak-tahta": "postgresql/keycloak-tahta",
    **{f"keycloak-{app}-sign-in": f"postgresql/keycloak-{app}-sign-in"
       for app in ("frigate", "goldilocks", "jenkins", "openbao", "t3-code-browser", "umami", "vikunja")},
}
# Generated in the cluster and used only there, so not in OpenBao.
GENERATED = {"flux-image-scan": "apps/production/jenkins/flux-image-scan-secret.yaml"}


def tracked_yaml():
    return [path.relative_to(ROOT).as_posix() for path in tracked("*.yaml")]


@lru_cache
def role_password_keys():
    """A PostgreSQL role's generated password: one OpenBao value under
    postgresql/, read in namespace postgresql (the DatabaseRole) and by its app."""
    # Rendered: most roles get their names from apps/base/postgresql/database.
    secrets = {row["spec"]["passwordSecret"]["name"]
               for path in ACTIVE for row in rendered(path) if row["kind"] == "DatabaseRole"}
    return {secret: f"postgresql/{secret}" for secret in secrets}


def shared_keys():
    return {**SHARED_KEYS, **role_password_keys()}


def external_secret_files():
    for name in tracked_yaml():
        text = (ROOT / name).read_text(encoding="utf-8")
        if re.search(r"(?m)^kind: ExternalSecret$", text):
            yield name, text, yaml.safe_load(text)


def test_secret_files_are_named_secret_yaml():
    """A file whose objects are all ExternalSecrets or Secrets is <name>-secret.yaml."""
    secret_files = []
    for name in tracked_yaml():
        kinds = set(re.findall(r"(?m)^kind: (\S+)$", (ROOT / name).read_text(encoding="utf-8", errors="replace")))
        if kinds and kinds <= {"ExternalSecret", "Secret"}:
            secret_files.append(name)
    assert len(secret_files) >= 30
    assert [name for name in secret_files if not name.endswith("-secret.yaml")] == []


def test_only_bootstrap_files_are_sops_encrypted():
    encrypted = {name for name in tracked_yaml()
                 if re.search(r"(?m)^sops:$", (ROOT / name).read_text(encoding="utf-8", errors="replace"))}
    assert encrypted == SOPS_FILES


def test_only_democratic_csi_decrypts():
    decrypting = set()
    for manifest in (ROOT / "clusters/homelab").glob("*.yaml"):
        for row in yaml.safe_load_all(manifest.read_text(encoding="utf-8")):
            if row and row["kind"] == "Kustomization" and "decryption" in row["spec"]:
                decrypting.add(row["metadata"]["name"])
    assert decrypting == {"democratic-csi"}


def openbao_key(row):
    """The one OpenBao key an ExternalSecret reads, after checking the rest of it."""
    name, spec = row["metadata"]["name"], row["spec"]
    assert spec["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "openbao"}, name
    assert spec["target"]["name"] == name
    keys = {item["remoteRef"]["key"] for item in spec["data"]}
    assert len(keys) == 1, name
    [key] = keys
    assert key.endswith("/" + name), name
    for item in spec["data"]:
        assert item["remoteRef"]["property"] == item["secretKey"], name
    if "template" in spec["target"]:
        # Without Merge the template would drop the fetched keys.
        assert spec["target"]["template"]["mergePolicy"] == "Merge", name
    return key


def test_external_secret_files_name_their_openbao_key():
    # A file in a shared component has a placeholder name; the rendered objects
    # are checked below.
    files = list(external_secret_files())
    assert len(files) >= 30
    for name, text, row in files:
        if name in GENERATED.values():
            assert GENERATED[row["metadata"]["name"]] == name
            assert "secretStoreRef" not in row["spec"] and "data" not in row["spec"]
            continue
        assert text.startswith(f"# Values: OpenBao secret/{openbao_key(row)} (KV v2).\n"), name


@pytest.mark.parametrize("path", ACTIVE)
def test_external_secrets_read_their_own_openbao_key(path):
    for row in rendered(path):
        if row["kind"] == "ExternalSecret" and row["metadata"]["name"] not in GENERATED:
            name = row["metadata"]["name"]
            assert openbao_key(row) == shared_keys().get(name, f"{row['metadata']['namespace']}/{name}")


@pytest.mark.parametrize("path", ACTIVE)
def test_no_plain_secrets_in_git(path):
    assert not [row["metadata"]["name"] for row in rendered(path) if row["kind"] == "Secret"]


def test_role_passwords_are_generated_once_into_openbao():
    # The main cluster's roles (apps/production), the pantry's (apps/dev) and
    # the superuser (apps/base/postgresql).
    rows = rendered("apps/production") + rendered("apps/dev") + rendered("apps/base/postgresql")
    roles = [row for row in rows if row["kind"] == "DatabaseRole"]
    pushes = {row["metadata"]["name"]: row for row in rows if row["kind"] == "PushSecret"}
    assert len(roles) >= 5
    for role in roles + [{"spec": {"passwordSecret": {"name": "postgres-superuser"}}}]:
        secret = role["spec"]["passwordSecret"]["name"]
        push = pushes[secret]["spec"]
        # Written once; a later sync never replaces a password the apps use.
        assert push["updatePolicy"] == "IfNotExists", secret
        assert push["secretStoreRefs"] == [{"kind": "SecretStore", "name": "openbao-passwords"}], secret
        assert push["selector"]["generatorRef"]["kind"] == "Password", secret
        [item] = push["data"]
        assert item["match"]["remoteRef"] == {"remoteKey": f"postgresql/{secret}", "property": "password"}
