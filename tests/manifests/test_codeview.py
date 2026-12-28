"""codeview reads the code of strangers, on a public host: isolated from the node, the LAN and the cluster, and open only
to the accounts on its list."""

import re

import test_ai_box as ai_box
from private_values import need


APP = "apps/production/codeview"


def one(kind, name="codeview"):
    [row] = [row for row in ai_box.build(APP) if row["kind"] == kind and row["metadata"]["name"] == name]
    return row


def pod():
    return one("Deployment")["spec"]["template"]["spec"]


def policies():
    return {row["metadata"]["name"]: row["spec"] for row in ai_box.build(APP) if row["kind"] == "NetworkPolicy"}


def settings():
    """The environment of the site: plain values, and the (Secret, key) of the others."""
    [container] = pod()["containers"]
    assert "envFrom" not in container
    secret = lambda item: item["valueFrom"]["secretKeyRef"]
    return {item["name"]: item["value"] if "value" in item else (secret(item)["name"], secret(item)["key"], secret(item).get("optional", False))
            for item in container["env"]}


def test_only_https_gets_out_and_nothing_gets_in_by_default():
    every = policies()["internet-only"]
    assert every["podSelector"] == {} and every["policyTypes"] == ["Ingress", "Egress"] and "ingress" not in every
    assert every["egress"] == [ai_box.DNS, {**ai_box.INTERNET, "ports": [{"protocol": "TCP", "port": 443}]}]


def test_the_only_way_to_the_site_is_traefik():
    rules = policies()
    assert set(rules) == {"internet-only", "codeview"}
    assert rules["codeview"] == {
        "podSelector": {"matchLabels": {"app": "codeview"}}, "policyTypes": ["Ingress"],
        "ingress": [{"from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}],
                     "ports": [{"protocol": "TCP", "port": 8080}]}]}
    assert one("Deployment")["spec"]["template"]["metadata"]["labels"] == {"app": "codeview"}


def test_the_code_of_strangers_stays_in_its_sandbox():
    spec = pod()
    assert spec["runtimeClassName"] == "gvisor"
    assert spec["automountServiceAccountToken"] is False
    assert spec["securityContext"]["runAsNonRoot"] is True
    [container] = spec["containers"]
    security = container["securityContext"]
    assert security["readOnlyRootFilesystem"] is True and security["allowPrivilegeEscalation"] is False
    assert security["capabilities"] == {"drop": ["ALL"]}
    # The site holds the secret of its sign-in, so it reads the code in a sandbox of its own. Without one it does not
    # start, unless somebody turns that off here.
    assert "SANDBOX" not in settings()


def test_a_clone_cannot_fill_the_node():
    [volume] = pod()["volumes"]
    [mount] = pod()["containers"][0]["volumeMounts"]
    assert volume["emptyDir"]["sizeLimit"] == "4Gi"
    assert mount == {"name": volume["name"], "mountPath": "/data"}


def test_a_large_repository_does_not_starve_the_node():
    # A pod that asks for little lands on the smallest node, and one page of a large repository fills that.
    resources = pod()["containers"][0]["resources"]
    assert resources["requests"]["memory"] == "3Gi" and resources["limits"]["memory"] == "6Gi"
    # An update does not wait for a node that has as much room again.
    assert one("Deployment")["spec"]["strategy"]["rollingUpdate"] == {"maxSurge": 0, "maxUnavailable": 1}


def test_only_named_accounts_read():
    # The site does not start when one of the first five is missing or empty, so none may be left out. The other two
    # are for the summaries under pull requests.
    assert settings() == {
        "SITE": settings()["SITE"],
        "GITHUB_APP": "codeview-bariss-dev",
        "GITHUB_CLIENT_ID": ("github-app", "client-id", False),
        "GITHUB_CLIENT_SECRET": ("github-app", "client-secret", False),
        "READERS": ("github-app", "readers", False),
        "GITHUB_WEBHOOK_SECRET": ("github-app", "webhook-secret", False),
        "GITHUB_PRIVATE_KEY": ("github-app", "private-key", False),
    }
    assert one("Deployment")["metadata"]["annotations"] == {"reloader.stakater.com/auto": "true"}


def test_the_public_host_comes_through_the_tunnel():
    ingress = one("Ingress")
    assert ingress["metadata"]["annotations"] == {"traefik.ingress.kubernetes.io/router.entrypoints": "web"}
    [rule] = ingress["spec"]["rules"]
    [path] = rule["http"]["paths"]
    assert path["path"] == "/"
    assert path["backend"]["service"] == {"name": "codeview", "port": {"name": "http"}}


def test_the_site_and_the_route_name_the_same_public_host():
    [rule] = one("Ingress")["spec"]["rules"]
    assert settings()["SITE"] == f"https://{rule['host']}"
    assert rule["host"] == f"codeview.{need('DOMAIN')}"


def test_the_image_is_the_one_jenkins_builds():
    [container] = pod()["containers"]
    assert re.fullmatch(r"ghcr\.io/barissekerciler/codeview:main-\d+-[0-9a-f]{8}", container["image"])
