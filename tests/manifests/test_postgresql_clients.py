"""Apps reach PostgreSQL at the CloudNativePG primary, each with its own role, and nothing else does."""

from flux_build import rendered

PRIMARY = "postgres-rw.postgresql.svc"
PANTRY = "postgres-pantry-rw.postgresql.svc"


def test_every_role_password_reaches_an_app_namespace():
    # Each DatabaseRole's password Secret is read in namespace postgresql (for
    # CloudNativePG) and by at least one app, from the same OpenBao key.
    rows = rendered("apps/production") + rendered("apps/dev") + rendered("apps/base/postgresql")
    roles = {row["spec"]["passwordSecret"]["name"] for row in rows if row["kind"] == "DatabaseRole"}
    readers = {}
    for row in rows:
        if row["kind"] == "ExternalSecret" and row["metadata"]["name"] in roles:
            readers.setdefault(row["metadata"]["name"], set()).add(row["metadata"]["namespace"])
    for secret in roles:
        assert "postgresql" in readers[secret], secret
        assert readers[secret] - {"postgresql"}, f"no app reads {secret}"


def test_only_the_clients_reach_postgresql():
    [policy] = [row for row in rendered("apps/base/postgresql") if row["kind"] == "NetworkPolicy"]
    assert policy["metadata"]["namespace"] == "postgresql" and policy["spec"]["podSelector"] == {}
    own, clients, metrics = policy["spec"]["ingress"]

    def namespace(name):
        return {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": name}}}

    assert own == {"from": [{"podSelector": {}}, namespace("cnpg-system")]}
    assert metrics == {"from": [namespace("monitoring")], "ports": [{"protocol": "TCP", "port": 9187}]}
    assert clients["ports"] == [{"protocol": "TCP", "port": 5432}]
    named, labelled = clients["from"]
    # Tenant namespaces by a label they set themselves, so this repository names none of them.
    assert labelled == {"namespaceSelector": {"matchLabels": {"home.bariss.dev/postgres-client": "true"}}}
    [names] = named["namespaceSelector"]["matchExpressions"]
    assert (names["key"], names["operator"]) == ("kubernetes.io/metadata.name", "In")
    # Every namespace that reads a role's password, the AI box,
    # its sandbox, and media, where a tenant runs an app with a database.
    rows = rendered("apps/production") + rendered("apps/dev")
    roles = {row["spec"]["passwordSecret"]["name"] for row in rows if row["kind"] == "DatabaseRole"}
    readers = {row["metadata"]["namespace"] for row in rows
               if row["kind"] == "ExternalSecret" and row["metadata"]["name"] in roles}
    assert set(names["values"]) == readers - {"postgresql"} | {"media", "t3-code", "t3-code-agents"}


def test_database_urls_point_at_the_primary():
    rows = rendered("apps/production") + rendered("apps/dev")
    urls = [url for row in rows if row["kind"] == "ExternalSecret"
            for key, url in ((row["spec"]["target"].get("template") or {}).get("data") or {}).items()
            if key.endswith("DATABASE_URL")]
    assert urls
    for url in urls:
        assert any(f"@{host}.cluster.local:5432/" in url for host in (PRIMARY, PANTRY)), url
        assert "{{ .password }}" in url, url


def test_only_expendable_databases_live_in_the_pantry():
    # Whatever matters stays in the backed-up main cluster; the pantry holds
    # tenants' expendable databases.
    clusters = {path: {row["spec"]["name"]: row["spec"]["cluster"]["name"]
                       for row in rendered(path) if row["kind"] == "Database"}
                for path in ("apps/production", "apps/dev")}
    assert set(clusters["apps/production"].values()) == {"postgres"}
    assert clusters["apps/dev"] == {}
    assert [row["metadata"]["name"] for row in rendered("apps/dev")
            if row["kind"] == "Cluster"] == ["postgres-pantry"]
    rows = rendered("apps/production") + rendered("apps/dev")
    # A database's owner exists in the database's cluster.
    roles = {(row["spec"]["name"], row["spec"]["cluster"]["name"]) for row in rows if row["kind"] == "DatabaseRole"}
    for row in rows:
        if row["kind"] == "Database":
            assert (row["spec"]["owner"], row["spec"]["cluster"]["name"]) in roles, row["spec"]["name"]
