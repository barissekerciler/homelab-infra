"""The Claude Code box runs on the subscription, dials out only and keeps its home on iSCSI."""

from functools import lru_cache
from pathlib import Path
import re
import subprocess

import yaml

from adguard_rules import CLUSTER, resolve
from private_values import home, need, oauth2_proxy_url


ROOT = Path(__file__).resolve().parents[2]
APP = "apps/production/ai-box/claude-code"
SANDBOX = "apps/production/ai-box/claude-agents"
# Every path a Flux Kustomization in clusters/homelab applies.
PATHS = sorted({line.split("path:", 1)[1].strip().removeprefix("./")
                for f in (ROOT / "clusters/homelab").glob("*.yaml")
                for line in f.read_text(encoding="utf-8").splitlines()
                if line.strip().startswith("path: ./")})
BOX = {"kind": "ServiceAccount", "name": "claude-code", "namespace": "claude-code"}
# Namespaces with private data: the box reads no objects there and reaches none
# of their pods.
PRIVATE = {"frigate", "immich", "mail", "nextcloud", "openbao"}
# The other boxes' namespaces.
OTHER_BOXES = {"antigravity", "antigravity-agents", "codex", "codex-agents", "t3-code", "t3-code-agents"}
# The Grok bot's namespace; no box reads it.
GROK = {"grok-bot"}
# The agents' mailbox: they reach its Service and read nothing in its namespace.
MAILBOX = {"tahta"}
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


def files(rows=None):
    """What the pod finds in /opt/box: the files all boxes share and its own."""
    maps = {row["metadata"]["name"]: row["data"] for row in rows or rendered() if row["kind"] == "ConfigMap"}
    assert not set(maps["box-common"]) & set(maps["box"])
    return maps["box-common"] | maps["box"]


def env(container):
    return {row["name"]: row.get("value") for row in container["env"]}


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


def test_only_tahta_reaches_the_box_and_only_its_webhook():
    # The other Service and the Ingress are the browser's.
    assert {(row["kind"], row["metadata"]["name"]) for row in rendered()
            if row["kind"] in {"Service", "Ingress", "IngressRoute"}} == {
        ("Service", "claude-code"), ("Service", "claude-browser"), ("Ingress", "claude-browser")}
    assert one("Service", "claude-browser")["spec"]["selector"] == {"app": "claude-browser"}
    policy = one("NetworkPolicy", "claude-code")
    assert policy["spec"]["podSelector"] == {"matchLabels": {"app": "claude-code"}}
    assert policy["spec"]["policyTypes"] == ["Ingress", "Egress"]
    assert policy["spec"]["ingress"] == [{
        "from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "tahta"}},
                  "podSelector": {"matchLabels": {"app": "tahta"}}}],
        "ports": [{"protocol": "TCP", "port": 8787}]}]


def box_bindings(kind, box=BOX):
    """The bindings of `kind` that name the box's ServiceAccount, or every ServiceAccount of its namespace."""
    subjects = (box, {"kind": "Group", "name": "system:serviceaccounts:" + box["namespace"]})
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
    assert {(row["kind"], row["metadata"]["name"]) for row in rendered()
            if row["kind"] in {"Role", "ClusterRole"}} == {
        ("ClusterRole", "claude-code-read"), ("ClusterRole", "claude-code-read-namespaced"),
        ("Role", "claude-code-delete-pods")}


def test_the_box_reads_namespaces_one_by_one_and_never_the_private_ones():
    namespaces = {row["metadata"]["name"] for row in everything() if row["kind"] == "Namespace"}
    assert PRIVATE <= namespaces and not BUILT_IN & namespaces
    bound = {}
    for row in box_bindings("RoleBinding"):
        assert row["subjects"] == [BOX], row["metadata"]
        # The one Role is the box's own, in its own namespace.
        assert row["roleRef"]["kind"] == (
            "Role" if row["roleRef"]["name"] == "claude-code-delete-pods" else "ClusterRole")
        bound.setdefault(row["metadata"]["namespace"], set()).add(row["roleRef"]["name"])
    # `view` holds no Secrets; the box is admin only in its sandbox.
    read = {"view", "claude-code-read-namespaced"}
    expected = {name: set(read) for name in (namespaces | BUILT_IN) - PRIVATE - OTHER_BOXES - GROK - MAILBOX}
    expected["claude-agents"] = read | {"admin"}
    expected["claude-code"] = read | {"claude-code-delete-pods"}
    assert bound == expected
    [rule] = one("ClusterRole", "claude-code-read-namespaced")["rules"]
    assert rule["verbs"] == ["get", "list", "watch"]
    assert "" not in rule["apiGroups"]


def test_the_box_restarts_its_browser_and_does_nothing_else_in_its_namespace():
    # Deleting the pod is enough for a restart. exec would run commands beside
    # the profile, and a write on the Deployment could mount the pull secret.
    role = one("Role", "claude-code-delete-pods")
    assert role["metadata"]["namespace"] == "claude-code"
    assert role["rules"] == [{"apiGroups": [""], "resources": ["pods"], "verbs": ["delete"]}]
    binding = one("RoleBinding", "claude-code-delete-pods")
    assert binding["metadata"]["namespace"] == "claude-code" and binding["subjects"] == [BOX]
    assert "delete pod -l app=$BROWSER" in files()["box.md"]


def test_private_data_is_out_of_network_reach():
    internet, nodes, dns, clients, browser = one("NetworkPolicy", "claude-code")["spec"]["egress"]
    # An allow list: the internet, the nodes on three ports, cluster DNS,
    # labelled namespaces and the browser's MCP port.
    assert internet == INTERNET
    # The API, AdGuard and Traefik's hostPort; not Talos apid (50000), etcd
    # (2379) or the kubelet (10250).
    assert len(node_rule(nodes, [("TCP", 6443), ("TCP", 53), ("UDP", 53), ("TCP", 443)])) == len(NODES)
    assert dns == DNS
    assert clients == {"to": [{"namespaceSelector": {"matchLabels": {CLIENT: "true"}}}]}
    assert browser == {"to": [{"podSelector": {"matchLabels": {"app": "claude-browser"}}}],
                       "ports": [{"protocol": "TCP", "port": 8931}]}


def test_the_node_rule_names_the_nodes():
    nodes = one("NetworkPolicy", "claude-code")["spec"]["egress"][1]
    assert {peer["ipBlock"]["cidr"] for peer in nodes["to"]} == {need(key) + "/32" for key in NODES}


def test_only_these_namespaces_admit_the_box():
    # A tenant namespace sets the label in the tenant's repository.
    labelled = {row["metadata"]["name"] for row in everything() if row["kind"] == "Namespace"
                and CLIENT in (row["metadata"].get("labels") or {})}
    assert labelled == {"claude-agents", "traefik", "monitoring", "postgresql", "tahta"}


def test_claude_runs_without_root():
    container = pod()["containers"][0]
    assert container["securityContext"] == {
        "runAsNonRoot": True, "runAsUser": 1000, "runAsGroup": 1000,
        "allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}
    # Remote Control refuses API keys and setup tokens.
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"} & set(env(container))


def agents():
    return build(SANDBOX)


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
    # CPU at most half a node per container, like every container in Git,
    # and a cap on what a container writes to the node's disk.
    assert limits[0]["max"]["cpu"] == limits[0]["default"]["cpu"] == "2"
    assert {"cpu", "ephemeral-storage"} <= set(limits[0]["defaultRequest"])
    assert "ephemeral-storage" in limits[0]["default"] and "ephemeral-storage" in limits[0]["max"]
    # Pods, CPU, node disk, objects in etcd, claims and the storage they ask
    # the NAS for are counted too.
    hard = agents_one("ResourceQuota", "claude-agents")["spec"]["hard"]
    assert {"requests.memory", "requests.cpu", "requests.ephemeral-storage", "limits.ephemeral-storage",
            "pods", "persistentvolumeclaims", "requests.storage", "count/secrets", "count/configmaps",
            "count/services", "count/jobs.batch"} <= set(hard)


def storage_classes():
    """Every StorageClass Flux creates: StorageClass objects and the classes democratic-csi's charts make."""
    classes = {}
    for row in everything():
        if row["kind"] == "StorageClass":
            classes[row["metadata"]["name"]] = row.get("reclaimPolicy", "Delete")
        if row["kind"] == "HelmRelease":
            for item in (row["spec"].get("values") or {}).get("storageClasses") or []:
                classes[item["name"]] = item.get("reclaimPolicy", "Delete")
    return classes


def test_claude_agents_claims_use_only_a_class_that_deletes_its_disk():
    classes = storage_classes()
    # The NAS classes in Git, so the scan sees the chart values.
    assert classes["freenas-iscsi-csi"] == classes["freenas-nfs-csi"] == "Retain"
    assert classes["freenas-iscsi-csi-delete"] == "Delete"
    # A deleted claim on a Retain class leaves its volume on the NAS, outside
    # the quota; each such class, added later too, gets 0 claims here.
    hard = agents_one("ResourceQuota", "claude-agents")["spec"]["hard"]
    for name, policy in classes.items():
        key = f"{name}.storageclass.storage.k8s.io/persistentvolumeclaims"
        if policy == "Delete":
            assert key not in hard, name
        else:
            assert hard.get(key) == "0", name
    assert "freenas-iscsi-csi-delete" in files()["box.md"]


def test_claude_agents_pods_stay_off_the_host_and_the_nas():
    namespace = agents_one("Namespace", "claude-agents")
    assert namespace["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "baseline"
    assert namespace["metadata"]["annotations"]["kustomize.toolkit.fluxcd.io/prune"] == "disabled"
    # Same egress as the box itself, without the rule for the box's browser.
    policy = agents_one("NetworkPolicy", "claude-agents-egress")
    assert policy["spec"]["policyTypes"] == ["Egress"]
    assert policy["spec"]["egress"] == one("NetworkPolicy", "claude-code")["spec"]["egress"][:4]
    # Every pod, whatever labels the box gives it: no label opts out.
    assert policy["spec"]["podSelector"] == {}
    assert [row["metadata"]["name"] for row in agents() if row["kind"] == "NetworkPolicy"] == [
        "claude-agents-egress"]
    volumes = agents_one("ValidatingAdmissionPolicy", "claude-agents-volumes")
    expression = volumes["spec"]["validations"][0]["expression"]
    for kind in ("nfs", "iscsi", "hostPath", "csi"):
        assert f"has(v.{kind})" not in expression
    assert "has(v.persistentVolumeClaim)" in expression


# Only Flux and the namespace controller write the guarded kinds in
# claude-agents.
WRITERS = ["system:serviceaccount:flux-system:kustomize-controller",
           "system:serviceaccount:kube-system:namespace-controller"]


def only_flux_may_write(policy):
    assert policy["spec"]["failurePolicy"] == "Fail"
    [condition] = policy["spec"]["matchConditions"]
    expression = condition["expression"]
    assert expression.startswith("!(request.userInfo.username in [")
    assert re.findall(r'"([^"]*)"', expression) == WRITERS


def test_nobody_but_flux_touches_the_network_policy():
    policy = agents_one("ValidatingAdmissionPolicy", "claude-agents-network-policy")
    rule = policy["spec"]["matchConstraints"]["resourceRules"][0]
    assert rule["resources"] == ["networkpolicies", "ingresses"]
    assert set(rule["operations"]) == {"CREATE", "UPDATE", "DELETE"}
    only_flux_may_write(policy)
    assert policy["spec"]["validations"] == [{"expression": "false", "message": policy["spec"]["validations"][0]["message"]}]
    for name in ("claude-agents-volumes", "claude-agents-priority", "claude-agents-network-policy",
                 "claude-agents-controller-kinds", "claude-agents-services"):
        binding = agents_one("ValidatingAdmissionPolicyBinding", name)
        assert binding["spec"]["policyName"] == name
        assert binding["spec"]["validationActions"] == ["Deny"]
        assert binding["spec"]["matchResources"]["namespaceSelector"] == {
            "matchLabels": {"kubernetes.io/metadata.name": "claude-agents"}}


def test_nobody_but_flux_goes_through_controllers_or_publishes_ports():
    # Flux, ESO and cert-manager act with more rights than the box.
    policy = agents_one("ValidatingAdmissionPolicy", "claude-agents-controller-kinds")
    [rule] = policy["spec"]["matchConstraints"]["resourceRules"]
    assert {"source.toolkit.fluxcd.io", "kustomize.toolkit.fluxcd.io", "helm.toolkit.fluxcd.io",
            "image.toolkit.fluxcd.io", "notification.toolkit.fluxcd.io", "fluxcd.controlplane.io",
            "external-secrets.io", "generators.external-secrets.io", "cert-manager.io"} <= set(rule["apiGroups"])
    assert rule["resources"] == ["*"] and set(rule["operations"]) == {"CREATE", "UPDATE", "DELETE"}
    assert policy["spec"]["validations"][0]["expression"] == "false"
    only_flux_may_write(policy)
    # NodePorts and LoadBalancers answer on the nodes' LAN and Tailscale addresses.
    services = agents_one("ValidatingAdmissionPolicy", "claude-agents-services")
    expression = services["spec"]["validations"][0]["expression"]
    assert '"ClusterIP"' in expression and "externalIPs" in expression
    # No exception: Git holds no other kind of Service either.
    assert "matchConditions" not in services["spec"]
    # The store itself refuses the sandboxes. It serves claude-code, where the
    # box writes no ExternalSecrets and reads no Secrets.
    store = yaml.safe_load((ROOT / "infrastructure/external-secrets/store/cluster-secret-store.yaml")
                           .read_text(encoding="utf-8"))
    [condition] = store["spec"]["conditions"]
    [expression] = condition["namespaceSelector"]["matchExpressions"]
    assert expression["operator"] == "NotIn"
    assert expression["values"] == ["antigravity-agents", "claude-agents", "codex-agents", "grok-bot", "t3-code-agents"]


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
    assert {"cilium.io", "tuppr.home-operations.com", "postgresql.cnpg.io", "agents.x-k8s.io"} <= groups
    assert not {"helm.cattle.io", "k3s.cattle.io", "clickhouse.com"} & groups


def test_the_browser_runs_outside_the_sandbox():
    # Its pull secret opens every private package of the account, and the box
    # reads the Secrets of claude-agents.
    assert not [row["metadata"]["name"] for row in agents()
                if "browser" in row["metadata"]["name"] or row["kind"] in {
                    "Deployment", "Service", "Ingress", "Middleware", "PersistentVolumeClaim",
                    "PersistentVolume", "ExternalSecret", "Secret"}]
    spec = one("Deployment", "claude-browser")["spec"]["template"]["spec"]
    assert spec["imagePullSecrets"] == [{"name": "ghcr-pull"}]
    secret = one("ExternalSecret", "ghcr-pull")
    assert secret["metadata"]["namespace"] == "claude-code"
    assert secret["spec"]["target"]["template"]["type"] == "kubernetes.io/dockerconfigjson"
    # The profile's disk follows the claim into this namespace.
    claim = one("PersistentVolumeClaim", "claude-browser-data")
    volume = one("PersistentVolume", claim["spec"]["volumeName"])
    assert volume["spec"]["claimRef"] == {"namespace": "claude-code", "name": "claude-browser-data"}
    assert volume["spec"]["persistentVolumeReclaimPolicy"] == "Retain"


def test_the_browser_pod_holds_no_tokens():
    deployment = one("Deployment", "claude-browser")
    assert deployment["spec"]["strategy"] == {"type": "Recreate"}
    spec = deployment["spec"]["template"]["spec"]
    assert spec["automountServiceAccountToken"] is False
    assert not spec.get("serviceAccountName") and not spec.get("nodeSelector")
    [container] = spec["containers"]
    assert "envFrom" not in container
    assert {"persistentVolumeClaim", "emptyDir", "configMap"} >= {
        next(key for key in volume if key != "name") for volume in spec["volumes"]}


def test_the_browser_pod_runs_as_an_unprivileged_user():
    spec = one("Deployment", "claude-browser")["spec"]["template"]["spec"]
    context = spec["securityContext"]
    assert context["runAsNonRoot"] is True and context["runAsUser"] == 1000
    assert context["seccompProfile"] == {"type": "RuntimeDefault"}
    # Root wrote the profile volume once; the kubelet hands it to the pod's group.
    assert context["fsGroup"] == context["runAsGroup"] == 1000
    assert "initContainers" not in spec
    [container] = spec["containers"]
    assert container["securityContext"] == {"allowPrivilegeEscalation": False,
                                            "capabilities": {"drop": ["ALL"]}}


def test_the_browser_pod_installs_nothing_at_start():
    spec = one("Deployment", "claude-browser")["spec"]["template"]["spec"]
    [container] = spec["containers"]
    # The repository's own image, a build of one commit, pinned by its digest.
    assert re.fullmatch(r"ghcr\.io/[^/]+/claude-browser:main-\d+-[0-9a-f]{8}@sha256:[0-9a-f]{64}", container["image"])
    dockerfile = (ROOT / "apps/production/ai-box/base/browser/image/Dockerfile").read_text(encoding="utf-8")
    [base] = re.findall(r"^FROM (\S+)$", dockerfile, re.M)
    assert re.fullmatch(r"mcr\.microsoft\.com/playwright/mcp:v\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", base)
    assert re.findall(r"^USER (\S+)$", dockerfile, re.M)[-1] == "1000:1000"
    start = one("ConfigMap", "browser")["data"]["start.sh"]
    for installer in ("apt-get", "npx", "npm ", "curl", "wget", "pip "):
        assert installer not in start, installer
    # The default seccomp profile refuses the user namespaces Chromium's own sandbox creates.
    assert "--no-sandbox" in start
    # A killed pod's lock names a host that is gone; with it the profile would not open.
    assert "rm -f /data/profile/SingletonLock" in start
    assert start.index("rm -f /data/profile/SingletonLock") < start.index("node /app/cli.js")


def test_only_the_box_and_traefik_reach_the_browser():
    rules = one("NetworkPolicy", "claude-browser")["spec"]["ingress"]
    assert [rule["ports"] for rule in rules] == [[{"protocol": "TCP", "port": 8931}],
                                                 [{"protocol": "TCP", "port": 6080}]]
    box, traefik = (rule["from"] for rule in rules)
    # No namespaceSelector: the box's pod in this namespace, and no pod of the sandbox.
    assert box == [{"podSelector": {"matchLabels": {"app": "claude-code"}}}]
    assert traefik == [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]


def test_the_browser_listeners_check_who_calls_from_loopback():
    # Loopback is inside the pod, past the NetworkPolicy: the MCP server takes
    # only the Host the box uses, websockify only the screen host's Origin.
    start = one("ConfigMap", "browser")["data"]["start.sh"]
    [browser] = one("Deployment", "claude-browser")["spec"]["template"]["spec"]["containers"]
    assert '--allowed-hosts "$MCP_HOST"' in start and '"http://$BROWSER_HOST/mcp"' in files()["start.sh"]
    assert env(browser)["MCP_HOST"] == env(pod()["containers"][0])["BROWSER_HOST"] == (
        "claude-browser.claude-code.svc.cluster.local:8931")
    assert "--auth-plugin websockify.auth_plugins.ExpectOrigin" in start
    [ingress_host] = [rule["host"] for rule in one("Ingress", "claude-browser")["spec"]["rules"]]
    assert '--auth-source "https://$SCREEN_HOST"' in start and env(browser)["SCREEN_HOST"] == ingress_host


def test_the_browser_reaches_only_the_internet_dns_and_traefik():
    # None of the box's reach: no API, no client-labelled namespaces, no pod beside it.
    policy = one("NetworkPolicy", "claude-browser-egress")
    assert policy["spec"]["policyTypes"] == ["Egress"]
    internet, dns, traefik, nodes = policy["spec"]["egress"]
    assert internet == INTERNET and dns == DNS
    assert traefik == {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]}
    # The home hosts resolve to the nodes; no API (6443) and no AdGuard (53) for the browser.
    box_nodes = one("NetworkPolicy", "claude-code")["spec"]["egress"][1]
    assert node_rule(nodes, [("TCP", 443)]) == node_rule(
        box_nodes, [("TCP", 6443), ("TCP", 53), ("UDP", 53), ("TCP", 443)])


def test_the_box_and_its_browser_each_have_their_own_policies():
    # NetworkPolicies add up, so the box's wider egress must not select the
    # browser, and each of the two pods carries exactly one of the labels.
    selectors = {row["metadata"]["name"]: row["spec"]["podSelector"] for row in rendered()
                 if row["kind"] == "NetworkPolicy"}
    assert selectors == {
        "claude-code": {"matchLabels": {"app": "claude-code"}},
        "claude-browser": {"matchLabels": {"app": "claude-browser"}},
        "claude-browser-egress": {"matchLabels": {"app": "claude-browser"}},
    }
    labels = {row["metadata"]["name"]: row["spec"]["template"]["metadata"]["labels"]
              for row in rendered() if row["kind"] == "Deployment"}
    assert labels == {"claude-code": {"app": "claude-code"}, "claude-browser": {"app": "claude-browser"}}


def test_the_browser_screen_sits_behind_the_github_sign_in():
    host = home("agent-browser")
    ingress = one("Ingress", "claude-browser")
    assert [rule["host"] for rule in ingress["spec"]["rules"]] == [host]
    # The sign-in check needs the cookie, so it runs before the cookie is removed.
    assert ingress["metadata"]["annotations"]["traefik.ingress.kubernetes.io/router.middlewares"] == \
        "claude-code-claude-browser-auth@kubernetescrd,claude-code-claude-browser-strip-cookie@kubernetescrd"
    backend = ingress["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]
    assert backend == {"name": "claude-browser", "port": {"number": 6080}}
    auth = one("Middleware", "claude-browser-auth")["spec"]["forwardAuth"]
    assert auth["address"] == oauth2_proxy_url()
    for client in ("local", "tailscale"):
        assert resolve(host, client) == CLUSTER[client], client


def test_the_sign_in_cookie_never_reaches_the_browser_pod():
    # The cookie is valid for every home host, and a page that takes over
    # Chromium could read what arrives at its pod.
    strip = one("Middleware", "claude-browser-strip-cookie")
    assert strip["spec"] == {"headers": {"customRequestHeaders": {"Cookie": ""}}}
    middlewares = one("Ingress", "claude-browser")["metadata"]["annotations"][
        "traefik.ingress.kubernetes.io/router.middlewares"].split(",")
    assert middlewares.index("claude-code-claude-browser-auth@kubernetescrd") < middlewares.index(
        "claude-code-claude-browser-strip-cookie@kubernetescrd")


def test_the_tools_on_the_home_volume_are_named_releases():
    start = files()["start.sh"] + files()["setup.sh"]
    # Claude Code comes from its own installer and updates itself.
    assert "curl -fsSL https://claude.ai/install.sh | bash" in start
    # uv's versioned installer carries its release's checksums; mise's checks
    # the release's SHASUMS256.txt; Node's archive is checked in the script.
    assert re.search(r"https://astral\.sh/uv/\d+\.\d+\.\d+/install\.sh \|", start)
    assert re.search(r"https://mise\.run \| MISE_VERSION=v\d+\.\d+\.\d+ sh", start)
    assert re.search(r"base=https://nodejs\.org/dist/v24\.\d+\.\d+\n", start)
    assert "sha256sum -c" in start
    assert "latest" not in start
    # gh writes its own path, which carries its version, into git's settings.
    assert start.index("mise use -g") < start.index("mise upgrade -y") < start.index("gh auth setup-git")


def test_job_pods_start_from_a_release_that_image_automation_follows():
    image = agents_one("ConfigMap", "box-job")["data"]["image"]
    assert re.fullmatch(r"ghcr\.io/astral-sh/uv:\d+\.\d+\.\d+-python3\.13-trixie-slim@sha256:[0-9a-f]{64}", image)
    source = (ROOT / "apps/production/ai-box/base/sandbox/job-configmap.yaml").read_text(encoding="utf-8")
    assert f'image: {image} # {{"$imagepolicy": "flux-system:uv-python3-13"}}' in source
    # The script reads the image from the sandbox. A value in the box's own
    # ConfigMap would restart the box with every uv release.
    job = files()["job.sh"]
    assert "get configmap box-job -o jsonpath='{.data.image}'" in job
    assert "ghcr.io" not in job
    [box] = [volume["projected"]["sources"] for volume in pod()["volumes"] if "projected" in volume]
    assert box == [{"configMap": {"name": "box-common"}}, {"configMap": {"name": "box"}}]


def test_jobs_never_carry_git_or_agent_settings_either_way():
    # Code in the job pod must not plant hooks, git config or agent
    # settings beside the box's credentials.
    job = files()["job.sh"]
    [download] = [line for line in job.splitlines() if "| tar -C \"$dir\" -xf -" in line]
    assert "--exclude=./.start --exclude=./.exit $skip " in download
    # Nor does the job pod get them.
    [upload] = [line for line in job.splitlines() if line.strip().startswith('pack "$dir"')]
    assert " $skip " in upload
    [skip] = re.findall(r'^skip="(.*)"$', job, re.M)
    assert {f"--exclude=./{name}" for name in (".git", ".claude", ".codex", ".gemini", ".agents", ".cursor", ".opencode")} <= set(skip.split())
    # The pod states its node disk, which the sandbox's quota counts.
    assert "ephemeral-storage: $disk" in job


def test_the_box_refuses_an_account_that_can_push():
    login = files()["git-login.sh"]
    repos = re.search(r'^repos="([^"]+)"', login, re.M).group(1).split()
    assert repos == ["barissekerciler/homelab-infra", "barissekerciler-org/homelab-private"]
    assert "--jq '.permissions.push'" in login
    assert 'gh auth logout --hostname github.com --user "$login"' in login
    # The check runs before git is configured for the account.
    assert login.index("permissions.push") < login.index("git config --global")


NOT_PERSONAL = {"fluxcdbot@users.noreply.github.com"}


def test_no_email_address_in_the_repository():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", check=True).stdout.split()
    # A literal address, noreply ones included; tests build theirs from .env.
    address = re.compile(r"[\w.+-]+@(?:[\w-]+\.)+[a-z]{2,}", re.I)
    found = []
    for name in files:
        path = ROOT / name
        if path.suffix in {".png", ".jpg", ".ico", ".svg"} or not path.is_file():
            continue
        for match in address.findall(path.read_text(encoding="utf-8", errors="ignore")):
            if (match.lower() in NOT_PERSONAL or match.lower().startswith("git@")
                    or match.endswith((".service", ".socket", ".target"))):
                continue  # Flux's bot, SSH remotes, systemd unit instances
            found.append(f"{name}: {match}")
    assert found == []


def test_the_box_has_no_claude_ai_connectors():
    assert env(pod()["containers"][0])["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
