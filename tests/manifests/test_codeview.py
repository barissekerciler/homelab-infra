"""codeview reads the code of strangers: isolated from the node, the LAN and the cluster, and behind the GitHub sign-in."""

import re

import test_ai_box as ai_box
from private_values import home, oauth2_proxy_url


APP = "apps/production/codeview"


def one(kind, name="codeview"):
    [row] = [row for row in ai_box.build(APP) if row["kind"] == kind and row["metadata"]["name"] == name]
    return row


def pod():
    return one("Deployment")["spec"]["template"]["spec"]


def test_only_traefik_gets_in_and_only_https_gets_out():
    spec = one("NetworkPolicy")["spec"]
    assert spec["podSelector"] == {} and spec["policyTypes"] == ["Ingress", "Egress"]
    assert spec["ingress"] == [{
        "from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}],
        "ports": [{"protocol": "TCP", "port": 8080}]}]
    assert spec["egress"] == [ai_box.DNS, {**ai_box.INTERNET, "ports": [{"protocol": "TCP", "port": 443}]}]


def test_the_code_of_strangers_stays_in_its_sandbox():
    spec = pod()
    assert spec["runtimeClassName"] == "gvisor"
    assert spec["automountServiceAccountToken"] is False
    assert spec["securityContext"]["runAsNonRoot"] is True
    [container] = spec["containers"]
    security = container["securityContext"]
    assert security["readOnlyRootFilesystem"] is True and security["allowPrivilegeEscalation"] is False
    assert security["capabilities"] == {"drop": ["ALL"]}
    # No secret to steal: the site signs in nowhere.
    assert "env" not in container and "envFrom" not in container


def test_a_clone_cannot_fill_the_node():
    [volume] = pod()["volumes"]
    [mount] = pod()["containers"][0]["volumeMounts"]
    assert volume["emptyDir"]["sizeLimit"] == "4Gi"
    assert mount == {"name": volume["name"], "mountPath": "/data"}


def test_people_sign_in_first_and_the_cookie_stops_at_traefik():
    route = one("IngressRoute")["spec"]
    assert route["entryPoints"] == ["websecure"]
    [rule] = route["routes"]
    assert rule["match"] == f"Host(`{home('codeview')}`) && Method(`GET`)"
    assert rule["middlewares"] == [{"name": "codeview-auth"}, {"name": "codeview-strip-cookie"}]
    assert rule["services"] == [{"name": "codeview", "port": 8080}]
    assert one("Middleware", "codeview-auth")["spec"]["forwardAuth"]["address"] == oauth2_proxy_url()
    assert one("Middleware", "codeview-strip-cookie")["spec"]["headers"] == {"customRequestHeaders": {"Cookie": ""}}


def test_the_image_is_the_one_jenkins_builds():
    [container] = pod()["containers"]
    assert re.fullmatch(r"ghcr\.io/barissekerciler/codeview:main-\d+-[0-9a-f]{8}", container["image"])
