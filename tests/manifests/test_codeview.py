"""codeview reads the code of strangers, on a public host: isolated from the node, the LAN and the cluster, and behind a
sign-in that opens nothing else."""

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
    """The lines of the sign-in's config file."""
    text = one("HelmRelease", "oauth2-proxy")["spec"]["values"]["config"]["configFile"]
    return dict(line.split(" = ", 1) for line in text.splitlines())


def test_only_https_gets_out_and_nothing_gets_in_by_default():
    every = policies()["internet-only"]
    assert every["podSelector"] == {} and every["policyTypes"] == ["Ingress", "Egress"] and "ingress" not in every
    assert every["egress"] == [ai_box.DNS, {**ai_box.INTERNET, "ports": [{"protocol": "TCP", "port": 443}]}]


def test_the_only_way_to_the_site_is_the_sign_in():
    site, sign_in = {"app": "codeview"}, {"app.kubernetes.io/name": "oauth2-proxy"}
    rules = policies()
    assert set(rules) == {"internet-only", "codeview", "oauth2-proxy"}
    assert rules["codeview"] == {
        "podSelector": {"matchLabels": site}, "policyTypes": ["Ingress"],
        "ingress": [{"from": [{"podSelector": {"matchLabels": sign_in}}], "ports": [{"protocol": "TCP", "port": 8080}]}]}
    assert rules["oauth2-proxy"]["podSelector"] == {"matchLabels": sign_in}
    assert rules["oauth2-proxy"]["ingress"] == [{
        "from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}],
        "ports": [{"protocol": "TCP", "port": 4180}]}]
    assert rules["oauth2-proxy"]["egress"] == [{
        "to": [{"podSelector": {"matchLabels": site}}], "ports": [{"protocol": "TCP", "port": 8080}]}]
    assert pod_labels() == site
    assert not [row for row in ai_box.build(APP) if row["kind"] in ("Ingress", "IngressRoute")]
    assert settings()["upstreams"] == '[ "http://codeview:8080" ]'


def pod_labels():
    return one("Deployment")["spec"]["template"]["metadata"]["labels"]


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


def test_a_large_repository_does_not_starve_the_node():
    # A pod that asks for little lands on the smallest node, and one page of a large repository fills that.
    resources = pod()["containers"][0]["resources"]
    assert resources["requests"]["memory"] == "3Gi" and resources["limits"]["memory"] == "6Gi"
    # An update does not wait for a node that has as much room again.
    assert one("Deployment")["spec"]["strategy"]["rollingUpdate"] == {"maxSurge": 0, "maxUnavailable": 1}


def test_a_session_here_opens_no_home_host():
    config = settings()
    # Browsers send a "__Host-" cookie to the host that set it, and nowhere else.
    assert config["cookie_name"].startswith('"__Host-') and "cookie_domains" not in config
    template = one("ExternalSecret", "oauth2-proxy-secret")["spec"]["target"]["template"]["data"]
    assert "sha256sum" in template["cookie-secret"]


def test_only_named_accounts_sign_in():
    # Without a list, or with an empty one, everybody with an account could.
    assert settings()["github_users"] == f'[ "{need("GITHUB_USER")}" ]'
    [users] = one("HelmRelease", "oauth2-proxy")["spec"]["values"]["extraEnv"]
    assert users == {"name": "OAUTH2_PROXY_GITHUB_USERS",
                     "valueFrom": {"secretKeyRef": {"name": "oauth2-proxy-users", "key": "github-users"}}}


def test_the_public_host_comes_through_the_tunnel():
    host = f"codeview.{need('DOMAIN')}"
    ingress = one("HelmRelease", "oauth2-proxy")["spec"]["values"]["ingress"]
    assert ingress["hosts"] == [host] and ingress["path"] == "/"
    assert ingress["annotations"] == {"traefik.ingress.kubernetes.io/router.entrypoints": "web"}
    assert settings()["redirect_url"] == f'"https://{host}/oauth2/callback"'


def test_the_image_is_the_one_jenkins_builds():
    [container] = pod()["containers"]
    assert re.fullmatch(r"ghcr\.io/barissekerciler/codeview:main-\d+-[0-9a-f]{8}", container["image"])
