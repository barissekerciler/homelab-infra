"""The Claude Code box runs on the subscription, dials out only and keeps its home on iSCSI."""

from functools import lru_cache
from pathlib import Path
import re
import subprocess

import yaml

from adguard_rules import CLUSTER, resolve
from private_values import home, need, oauth2_proxy_url


ROOT = Path(__file__).resolve().parents[2]
APP = "apps/production/claude-code"
# Every path a Flux Kustomization in clusters/homelab applies.
PATHS = sorted({line.split("path:", 1)[1].strip().removeprefix("./")
                for f in (ROOT / "clusters/homelab").glob("*.yaml")
                for line in f.read_text(encoding="utf-8").splitlines()
                if line.strip().startswith("path: ./")})
BOX = {"kind": "ServiceAccount", "name": "claude-code", "namespace": "claude-code"}
# Photos, files, mail, recordings and every secret: the box reads nothing
# there, over the API or over the network.
PRIVATE = {"frigate", "immich", "mail", "nextcloud", "openbao"}
# Namespaces that exist without a manifest in this repository.
BUILT_IN = {"default", "flux-system", "kube-system"}
CLIENT = "home.bariss.dev/claude-box-client"
# Every private range: LAN and IoT hosts, pods, Services, the tailnet, link-local.
PRIVATE_RANGES = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16"]
INTERNET = {"to": [{"ipBlock": {"cidr": "0.0.0.0/0", "except": PRIVATE_RANGES}}]}
DNS = {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
               "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}],
       "ports": [{"protocol": "TCP", "port": 53}, {"protocol": "UDP", "port": 53}]}
NODES = ("HOMELAB_IP", "HOMELAB2_IP", "HOMELAB3_IP", "HOMELAB4_IP")


@lru_cache
def build(path):
    result = subprocess.run(["kustomize", "build", path], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", timeout=120, check=True)
    return [row for row in yaml.safe_load_all(result.stdout) if row]


def rendered():
    return build(APP)


def everything():
    """Every object Flux applies from this repository."""
    return [row for path in PATHS for row in build(path)]


def node_rule(rule, ports):
    """A rule for single addresses on `ports` and nothing else; returns the addresses."""
    assert set(rule) == {"to", "ports"}
    assert sorted((port["protocol"], port["port"]) for port in rule["ports"]) == sorted(ports)
    assert all(set(peer) == {"ipBlock"} and set(peer["ipBlock"]) == {"cidr"} for peer in rule["to"])
    blocks = [peer["ipBlock"]["cidr"] for peer in rule["to"]]
    assert all(block.endswith("/32") for block in blocks)
    return set(blocks)


def one(kind, name):
    rows = [row for row in rendered() if row["kind"] == kind and row["metadata"]["name"] == name]
    assert len(rows) == 1, f"expected one {kind}/{name}"
    return rows[0]


def pod():
    return one("Deployment", "claude-code")["spec"]["template"]["spec"]


def test_home_is_an_iscsi_volume_and_the_scheduler_picks_the_node():
    claim = one("PersistentVolumeClaim", "claude-code-home")
    assert claim["spec"]["storageClassName"] == "freenas-iscsi-csi"
    volume = one("PersistentVolume", claim["spec"]["volumeName"])
    assert volume["spec"]["csi"]["driver"] == "org.democratic-csi.iscsi"
    spec = pod()
    assert not spec.get("nodeSelector")
    assert not spec.get("affinity")
    assert one("Deployment", "claude-code")["spec"]["strategy"] == {"type": "Recreate"}


def test_the_box_preempts_rather_than_waits():
    # Remote Control reconnects its sessions only when it restarts within about four hours.
    priority = one("PriorityClass", pod()["priorityClassName"])
    assert priority["preemptionPolicy"] == "PreemptLowerPriority"
    assert priority["globalDefault"] is False
    assert priority["value"] > 0


def test_nothing_listens():
    assert not [row for row in rendered() if row["kind"] in {"Service", "Ingress", "IngressRoute"}]
    policy = one("NetworkPolicy", "claude-code")
    assert policy["spec"]["policyTypes"] == ["Ingress", "Egress"]
    assert "ingress" not in policy["spec"]


def box_bindings(kind):
    """The bindings of `kind` that name the box's ServiceAccount, or every ServiceAccount of its namespace."""
    subjects = (BOX, {"kind": "Group", "name": "system:serviceaccounts:claude-code"})
    return [row for row in everything() if row["kind"] == kind
            and any({key: value for key, value in subject.items() if key != "apiGroup"} in subjects
                    for subject in row.get("subjects") or [])]


def test_the_box_reads_only_cluster_scoped_kinds_cluster_wide():
    assert pod()["serviceAccountName"] == "claude-code"
    assert "automountServiceAccountToken" not in pod()
    # A ClusterRoleBinding to `view` would open pod logs and ConfigMaps in
    # the private namespaces.
    bindings = box_bindings("ClusterRoleBinding")
    assert {row["metadata"]["name"]: row["roleRef"]["name"] for row in bindings} == {
        "claude-code-read": "claude-code-read"}
    assert all(row["subjects"] == [BOX] for row in bindings)
    # Every kind here is cluster-scoped: a namespaced one would be readable in
    # every namespace.
    rules = one("ClusterRole", "claude-code-read")["rules"]
    assert all(rule["verbs"] == ["get", "list", "watch"] and len(rule["apiGroups"]) == 1 for rule in rules)
    assert {rule["apiGroups"][0]: set(rule["resources"]) for rule in rules} == {
        "": {"namespaces", "nodes", "persistentvolumes"},
        "metrics.k8s.io": {"nodes"},
        "storage.k8s.io": {"storageclasses", "volumeattachments", "csidrivers", "csinodes"},
        "apiextensions.k8s.io": {"customresourcedefinitions"},
        "admissionregistration.k8s.io": {"validatingadmissionpolicies", "validatingadmissionpolicybindings"},
        "networking.k8s.io": {"ingressclasses"},
        "scheduling.k8s.io": {"priorityclasses"},
        "cilium.io": {"ciliumnodes", "ciliumclusterwidenetworkpolicies", "ciliumcidrgroups",
                      "ciliumloadbalancerippools", "ciliuml2announcementpolicies", "ciliumpodippools"},
        "tuppr.home-operations.com": {"talosupgrades", "kubernetesupgrades"},
        "postgresql.cnpg.io": {"clusterimagecatalogs"},
    }
    assert not [row for row in rendered() if row["kind"] in {"Role", "ClusterRole"}
                and row["metadata"]["name"] not in {"claude-code-read", "claude-code-read-namespaced"}]


def test_the_box_reads_namespaces_one_by_one_and_never_the_private_ones():
    namespaces = {row["metadata"]["name"] for row in everything() if row["kind"] == "Namespace"}
    assert PRIVATE <= namespaces and not BUILT_IN & namespaces
    bound = {}
    for row in box_bindings("RoleBinding"):
        assert row["subjects"] == [BOX], row["metadata"]
        assert row["roleRef"]["kind"] == "ClusterRole"
        bound.setdefault(row["metadata"]["namespace"], set()).add(row["roleRef"]["name"])
    # `view` holds no Secrets; the box is admin only in its sandbox.
    read = {"view", "claude-code-read-namespaced"}
    expected = {name: set(read) for name in (namespaces | BUILT_IN) - PRIVATE}
    expected["claude-agents"] = read | {"admin"}
    assert bound == expected
    [rule] = one("ClusterRole", "claude-code-read-namespaced")["rules"]
    assert rule["verbs"] == ["get", "list", "watch"]
    assert "" not in rule["apiGroups"]


def test_private_data_is_out_of_network_reach():
    internet, nodes, dns, clients = one("NetworkPolicy", "claude-code")["spec"]["egress"]
    # An allow list: the internet without any private range, the nodes on
    # three ports, cluster DNS and the namespaces that carry the label.
    assert internet == INTERNET
    # The API, AdGuard and Traefik's hostPort; not Talos apid (50000), etcd
    # (2379) or the kubelet (10250).
    assert len(node_rule(nodes, [("TCP", 6443), ("TCP", 53), ("UDP", 53), ("TCP", 443)])) == len(NODES)
    assert dns == DNS
    assert clients == {"to": [{"namespaceSelector": {"matchLabels": {CLIENT: "true"}}}]}


def test_the_node_rule_names_the_nodes():
    nodes = one("NetworkPolicy", "claude-code")["spec"]["egress"][1]
    assert {peer["ipBlock"]["cidr"] for peer in nodes["to"]} == {need(key) + "/32" for key in NODES}


def test_only_these_namespaces_admit_the_box():
    # A tenant namespace sets the label in the tenant's repository.
    labelled = {row["metadata"]["name"] for row in everything() if row["kind"] == "Namespace"
                and CLIENT in (row["metadata"].get("labels") or {})}
    assert labelled == {"claude-agents", "traefik", "monitoring", "postgresql"}


def test_claude_runs_as_the_non_root_user():
    container = pod()["containers"][0]
    assert container["securityContext"]["runAsUser"] == 1000
    env = {row["name"]: row.get("value") for row in container["env"]}
    # Remote Control refuses API keys and setup tokens.
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"} & set(env)


def agents():
    return build("apps/production/claude-agents")


def agents_one(kind, name):
    rows = [row for row in agents() if row["kind"] == kind and row["metadata"]["name"] == name]
    assert len(rows) == 1, f"expected one {kind}/{name}"
    return rows[0]


def test_the_box_is_admin_in_claude_agents():
    binding = agents_one("RoleBinding", "claude-code-admin")
    assert binding["metadata"]["namespace"] == "claude-agents"
    assert binding["roleRef"] == {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "admin"}
    assert binding["subjects"] == [{"kind": "ServiceAccount", "name": "claude-code", "namespace": "claude-code"}]


def test_claude_agents_memory_is_requested_in_full_and_capped():
    limits = agents_one("LimitRange", "claude-agents")["spec"]["limits"]
    assert len(limits) == 1 and limits[0]["type"] == "Container"
    assert limits[0]["maxLimitRequestRatio"] == {"memory": "1"}
    assert limits[0]["default"]["memory"] == limits[0]["defaultRequest"]["memory"]
    # Each container and the namespace as a whole stay capped, so research pods cannot fill the node.
    assert "memory" in limits[0]["max"]
    # Pods, claims and the storage they ask the NAS for are counted too.
    assert {"requests.memory", "pods", "persistentvolumeclaims", "requests.storage"} <= set(
        agents_one("ResourceQuota", "claude-agents")["spec"]["hard"])
    browser = agents_one("Deployment", "claude-browser")["spec"]["template"]["spec"]["containers"][0]["resources"]
    assert browser["requests"]["memory"] == browser["limits"]["memory"]


def test_claude_agents_pods_stay_off_the_host_and_the_nas():
    namespace = agents_one("Namespace", "claude-agents")
    assert namespace["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "baseline"
    assert namespace["metadata"]["annotations"]["kustomize.toolkit.fluxcd.io/prune"] == "disabled"
    # Same egress as the box itself, for every pod but the browser.
    policy = agents_one("NetworkPolicy", "claude-agents-egress")
    assert policy["spec"]["policyTypes"] == ["Egress"]
    assert policy["spec"]["egress"] == one("NetworkPolicy", "claude-code")["spec"]["egress"]
    volumes = agents_one("ValidatingAdmissionPolicy", "claude-agents-volumes")
    expression = volumes["spec"]["validations"][0]["expression"]
    for kind in ("nfs", "iscsi", "hostPath", "csi"):
        assert f"has(v.{kind})" not in expression
    assert "has(v.persistentVolumeClaim)" in expression


def test_claude_service_accounts_cannot_touch_the_network_policy():
    policy = agents_one("ValidatingAdmissionPolicy", "claude-agents-network-policy")
    rule = policy["spec"]["matchConstraints"]["resourceRules"][0]
    assert rule["resources"] == ["networkpolicies", "ingresses"]
    assert set(rule["operations"]) == {"CREATE", "UPDATE", "DELETE"}
    condition = policy["spec"]["matchConditions"][0]["expression"]
    assert "system:serviceaccount:claude-code:" in condition
    assert "system:serviceaccount:claude-agents:" in condition
    assert policy["spec"]["validations"] == [{"expression": "false", "message": policy["spec"]["validations"][0]["message"]}]
    for name in ("claude-agents-volumes", "claude-agents-priority", "claude-agents-network-policy",
                 "claude-agents-controller-kinds", "claude-agents-services"):
        binding = agents_one("ValidatingAdmissionPolicyBinding", name)
        assert binding["spec"]["policyName"] == name
        assert binding["spec"]["validationActions"] == ["Deny"]
        assert binding["spec"]["matchResources"]["namespaceSelector"] == {
            "matchLabels": {"kubernetes.io/metadata.name": "claude-agents"}}


def test_claude_service_accounts_cannot_go_through_controllers_or_publish_ports():
    # Flux applies as cluster-admin, ESO reads every OpenBao path and
    # cert-manager issues public certificates; admin in claude-agents would
    # otherwise reach all three.
    policy = agents_one("ValidatingAdmissionPolicy", "claude-agents-controller-kinds")
    [rule] = policy["spec"]["matchConstraints"]["resourceRules"]
    assert {"source.toolkit.fluxcd.io", "kustomize.toolkit.fluxcd.io", "helm.toolkit.fluxcd.io",
            "image.toolkit.fluxcd.io", "notification.toolkit.fluxcd.io", "fluxcd.controlplane.io",
            "external-secrets.io", "generators.external-secrets.io", "cert-manager.io"} <= set(rule["apiGroups"])
    assert rule["resources"] == ["*"] and set(rule["operations"]) == {"CREATE", "UPDATE", "DELETE"}
    assert policy["spec"]["validations"][0]["expression"] == "false"
    assert "system:serviceaccount:claude-agents:" in policy["spec"]["matchConditions"][0]["expression"]
    # NodePorts and LoadBalancers answer on the nodes' LAN and Tailscale addresses.
    services = agents_one("ValidatingAdmissionPolicy", "claude-agents-services")
    expression = services["spec"]["validations"][0]["expression"]
    assert '"ClusterIP"' in expression and "externalIPs" in expression
    assert "system:serviceaccount:claude-code:" in services["spec"]["matchConditions"][0]["expression"]
    # The store itself refuses both claude namespaces.
    store = yaml.safe_load((ROOT / "infrastructure/external-secrets/store/cluster-secret-store.yaml")
                           .read_text(encoding="utf-8"))
    [condition] = store["spec"]["conditions"]
    [expression] = condition["namespaceSelector"]["matchExpressions"]
    assert expression["operator"] == "NotIn"
    assert {"claude-agents", "claude-code"} <= set(expression["values"])


def test_claude_agents_pods_cannot_evict_other_workloads():
    policy = agents_one("ValidatingAdmissionPolicy", "claude-agents-priority")
    [rule] = policy["spec"]["matchConstraints"]["resourceRules"]
    assert rule["resources"] == ["pods"] and rule["operations"] == ["CREATE"]
    # Controllers create the pods of the box's Deployments and Jobs, so the
    # rule holds for every user.
    assert "matchConditions" not in policy["spec"]
    [validation] = policy["spec"]["validations"]
    assert re.findall(r'"([^"]*)"', validation["expression"]) == ["", "homelab-batch"]
    assert "!has(object.spec.priorityClassName)" in validation["expression"]
    batch = [row for row in build("infrastructure") if row["kind"] == "PriorityClass"
             and row["metadata"]["name"] == "homelab-batch"]
    assert len(batch) == 1 and batch[0]["value"] < 0 and batch[0]["preemptionPolicy"] == "Never"


def test_the_box_reads_the_platform_kinds_and_no_leftover_groups():
    groups = {group for rule in one("ClusterRole", "claude-code-read-namespaced")["rules"]
              for group in rule["apiGroups"]}
    assert {"cilium.io", "tuppr.home-operations.com", "postgresql.cnpg.io"} <= groups
    assert not {"helm.cattle.io", "k3s.cattle.io", "clickhouse.com"} & groups


def test_the_browser_pod_holds_no_tokens():
    deployment = agents_one("Deployment", "claude-browser")
    assert deployment["spec"]["strategy"] == {"type": "Recreate"}
    spec = deployment["spec"]["template"]["spec"]
    assert spec["automountServiceAccountToken"] is False
    assert not spec.get("serviceAccountName") and not spec.get("nodeSelector")
    [container] = spec["containers"]
    assert "envFrom" not in container
    assert {"persistentVolumeClaim", "emptyDir", "configMap"} >= {
        next(key for key in volume if key != "name") for volume in spec["volumes"]}


def test_only_the_box_and_traefik_reach_the_browser():
    rules = agents_one("NetworkPolicy", "claude-browser")["spec"]["ingress"]
    assert [rule["ports"] for rule in rules] == [[{"protocol": "TCP", "port": 8931}],
                                                 [{"protocol": "TCP", "port": 6080}]]
    box, traefik = (rule["from"] for rule in rules)
    assert box == [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "claude-code"}},
                    "podSelector": {"matchLabels": {"app": "claude-code"}}}]
    assert traefik == [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]


def test_the_browser_reaches_only_the_internet_dns_and_traefik():
    policy = agents_one("NetworkPolicy", "claude-browser-egress")
    assert policy["spec"]["policyTypes"] == ["Egress"]
    internet, dns, traefik, nodes = policy["spec"]["egress"]
    assert internet == INTERNET and dns == DNS
    assert traefik == {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]}
    # The home hosts resolve to the nodes; no API (6443) and no AdGuard (53) for the browser.
    box_nodes = one("NetworkPolicy", "claude-code")["spec"]["egress"][1]
    assert node_rule(nodes, [("TCP", 443)]) == node_rule(
        box_nodes, [("TCP", 6443), ("TCP", 53), ("UDP", 53), ("TCP", 443)])


def test_every_claude_agents_pod_has_exactly_one_egress_policy():
    # NetworkPolicies add up, so the wider one must leave the browser out, and
    # a pod without the label must not fall between the two.
    label = {"app": "claude-browser"}
    selectors = {row["metadata"]["name"]: row["spec"]["podSelector"] for row in agents()
                 if row["kind"] == "NetworkPolicy" and "Egress" in row["spec"]["policyTypes"]}
    assert selectors == {
        "claude-browser-egress": {"matchLabels": label},
        "claude-agents-egress": {"matchExpressions": [
            {"key": "app", "operator": "NotIn", "values": ["claude-browser"]}]},
    }
    assert agents_one("Deployment", "claude-browser")["spec"]["template"]["metadata"]["labels"] == label


def test_the_browser_screen_sits_behind_the_github_sign_in():
    host = home("agent-browser")
    ingress = agents_one("Ingress", "claude-browser")
    assert [rule["host"] for rule in ingress["spec"]["rules"]] == [host]
    # The sign-in check needs the cookie, so it runs before the cookie is removed.
    assert ingress["metadata"]["annotations"]["traefik.ingress.kubernetes.io/router.middlewares"] == \
        "claude-agents-claude-browser-auth@kubernetescrd,claude-agents-claude-browser-strip-cookie@kubernetescrd"
    backend = ingress["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]
    assert backend == {"name": "claude-browser", "port": {"number": 6080}}
    auth = agents_one("Middleware", "claude-browser-auth")["spec"]["forwardAuth"]
    assert auth["address"] == oauth2_proxy_url()
    for client in ("local", "tailscale"):
        assert resolve(host, client) == CLUSTER[client], client


def test_the_sign_in_cookie_never_reaches_the_browser_pod():
    # The cookie is valid for every home host, and the box can read what
    # arrives at the pod behind the Service.
    strip = agents_one("Middleware", "claude-browser-strip-cookie")
    assert strip["spec"] == {"headers": {"customRequestHeaders": {"Cookie": ""}}}
    middlewares = agents_one("Ingress", "claude-browser")["metadata"]["annotations"][
        "traefik.ingress.kubernetes.io/router.middlewares"].split(",")
    assert middlewares.index("claude-agents-claude-browser-auth@kubernetescrd") < middlewares.index(
        "claude-agents-claude-browser-strip-cookie@kubernetescrd")


def test_the_tools_on_the_home_volume_are_named_releases():
    start = one("ConfigMap", "claude-code-box")["data"]["start.sh"]
    # Claude Code comes from its own installer and updates itself.
    assert "curl -fsSL https://claude.ai/install.sh | bash" in start
    # uv's versioned installer carries its release's checksums; mise's checks
    # the release's SHASUMS256.txt; Node's archive is checked in the script.
    assert re.search(r"https://astral\.sh/uv/\d+\.\d+\.\d+/install\.sh \|", start)
    assert re.search(r"https://mise\.run \| MISE_VERSION=v\d+\.\d+\.\d+ sh", start)
    assert re.search(r"base=https://nodejs\.org/dist/v24\.\d+\.\d+\n", start)
    assert "sha256sum -c" in start
    assert "latest" not in start


def test_job_pods_start_from_a_release_that_image_automation_follows():
    image = agents_one("ConfigMap", "box-job")["data"]["image"]
    assert re.fullmatch(r"ghcr\.io/astral-sh/uv:\d+\.\d+\.\d+-python3\.13-trixie-slim@sha256:[0-9a-f]{64}", image)
    source = (ROOT / "apps/production/claude-agents/job-configmap.yaml").read_text(encoding="utf-8")
    assert f'image: {image} # {{"$imagepolicy": "flux-system:uv-python3-13"}}' in source
    # The script reads the image from the sandbox. A value in the box's own
    # ConfigMap would restart the box with every uv release.
    job = one("ConfigMap", "claude-code-box")["data"]["job.sh"]
    assert "get configmap box-job -o jsonpath='{.data.image}'" in job
    assert "ghcr.io" not in job
    volumes = pod()["volumes"]
    assert [volume["configMap"]["name"] for volume in volumes if "configMap" in volume] == ["claude-code-box"]


def test_the_box_has_no_claude_ai_connectors():
    env = {row["name"]: row.get("value") for row in pod()["containers"][0]["env"]}
    assert env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
