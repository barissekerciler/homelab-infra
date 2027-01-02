"""The AI box: its rights, its sandbox, its network and its browser; test_t3_code.py checks what runs in it."""

import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml

from adguard_rules import CLUSTER, resolve
from flux_build import PATHS, find, rendered as build
from private_values import home, sign_in_url


ROOT = Path(__file__).resolve().parents[2]
APP = "apps/production/ai-box/t3-code"
SANDBOX = "apps/production/ai-box/t3-code-agents"
BOX = {"kind": "ServiceAccount", "name": "t3-code", "namespace": "t3-code"}
# Namespaces with private data: the box reads no objects there and reaches none
# of their pods.
PRIVATE = {"frigate", "immich", "mail", "nextcloud", "openbao"}
# The Grok bot's namespace; the box does not read it.
GROK = {"grok-bot"}
# The agents' mailbox: they reach its Service and read nothing in its namespace.
MAILBOX = {"tahta"}
# Namespaces that exist without a manifest in this repository.
BUILT_IN = {"default", "flux-system", "kube-system"}
CLIENT = "home.bariss.dev/t3-code-box-client"
# Every private range: LAN and IoT hosts, pods, Services, the tailnet, link-local.
PRIVATE_RANGES = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16"]
INTERNET = {"to": [{"ipBlock": {"cidr": "0.0.0.0/0", "except": PRIVATE_RANGES}}]}
DNS = {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
               "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}],
       "ports": [{"protocol": "TCP", "port": 53}, {"protocol": "UDP", "port": 53}]}
NODES = ("HOMELAB_IP", "HOMELAB2_IP", "HOMELAB3_IP", "HOMELAB4_IP")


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


def one(kind, name, path=APP):
    return find(path, kind, name)


def by_name(rows):
    return {(row["kind"], row["metadata"]["name"]): row for row in rows}


def files():
    """What the pod finds in /opt/box: the files of ai-box/base and its own."""
    maps = {row["metadata"]["name"]: row["data"] for row in rendered() if row["kind"] == "ConfigMap"}
    assert not set(maps["box-common"]) & set(maps["box"])
    return maps["box-common"] | maps["box"]


def env(container):
    return {row["name"]: row.get("value") for row in container["env"]}


def pod():
    return one("Deployment", "t3-code")["spec"]["template"]["spec"]


def test_home_is_an_iscsi_volume_and_the_scheduler_picks_the_node():
    claim = one("PersistentVolumeClaim", "t3-code-home")
    assert claim["spec"]["storageClassName"] == "freenas-iscsi-csi"
    volume = one("PersistentVolume", claim["spec"]["volumeName"])
    assert volume["spec"]["csi"]["driver"] == "org.democratic-csi.iscsi"
    spec = pod()
    assert not spec.get("nodeSelector")
    assert not spec.get("affinity")
    assert one("Deployment", "t3-code")["spec"]["strategy"] == {"type": "Recreate"}


def test_the_box_preempts_rather_than_waits():
    # Pending after a drain, the box would stop every agent in it.
    priority = one("PriorityClass", pod()["priorityClassName"])
    assert priority["preemptionPolicy"] == "PreemptLowerPriority"
    assert priority["globalDefault"] is False
    assert priority["value"] > 0


def test_only_tahta_and_traefik_reach_the_box():
    assert {(row["kind"], row["metadata"]["name"]) for row in rendered()
            if row["kind"] in {"Service", "Ingress", "IngressRoute"}} == {
        ("Service", "t3-code"), ("Ingress", "t3-code"),
        ("Service", "t3-code-browser"), ("Ingress", "t3-code-browser")}
    assert one("Service", "t3-code-browser")["spec"]["selector"] == {"app": "t3-code-browser"}
    policy = one("NetworkPolicy", "t3-code")
    assert policy["spec"]["policyTypes"] == ["Ingress", "Egress"]
    # Tahta's webhook, and T3 Code's server from its route.
    assert policy["spec"]["ingress"] == [
        {"from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "tahta"}},
                   "podSelector": {"matchLabels": {"app": "tahta"}}}],
         "ports": [{"protocol": "TCP", "port": 8787}]},
        {"from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}],
         "ports": [{"protocol": "TCP", "port": 3773}]}]


def box_bindings(kind, box=BOX):
    """The bindings of `kind` that name the box's ServiceAccount, or every ServiceAccount of its namespace."""
    subjects = (box, {"kind": "Group", "name": "system:serviceaccounts:" + box["namespace"]})
    return [row for row in everything() if row["kind"] == kind
            and any({key: value for key, value in subject.items() if key != "apiGroup"} in subjects
                    for subject in row.get("subjects") or [])]


def test_the_box_reads_only_cluster_scoped_kinds_cluster_wide():
    assert pod()["serviceAccountName"] == "t3-code"
    assert "automountServiceAccountToken" not in pod()
    # A ClusterRoleBinding to `view` would open pod logs and ConfigMaps in
    # the private namespaces.
    bindings = box_bindings("ClusterRoleBinding")
    assert {row["metadata"]["name"]: row["roleRef"]["name"] for row in bindings} == {
        "t3-code-read": "t3-code-read"}
    assert all(row["subjects"] == [BOX] for row in bindings)
    # Every kind here is cluster-scoped: a namespaced one would be readable in
    # every namespace.
    rules = one("ClusterRole", "t3-code-read")["rules"]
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
        ("ClusterRole", "t3-code-read"), ("ClusterRole", "t3-code-read-namespaced"),
        ("Role", "t3-code-delete-pods")}


def test_the_box_reads_namespaces_one_by_one_and_never_the_private_ones():
    namespaces = {row["metadata"]["name"] for row in everything() if row["kind"] == "Namespace"}
    # Flux must never own (and so never prune) kube-system and the other built-in ones.
    assert PRIVATE <= namespaces and not BUILT_IN & namespaces
    bound = {}
    for row in box_bindings("RoleBinding"):
        assert row["subjects"] == [BOX], row["metadata"]
        # The one Role is the box's own, in its own namespace.
        assert row["roleRef"]["kind"] == (
            "Role" if row["roleRef"]["name"] == "t3-code-delete-pods" else "ClusterRole")
        bound.setdefault(row["metadata"]["namespace"], set()).add(row["roleRef"]["name"])
    # `view` holds no Secrets; the box is admin only in its sandbox.
    read = {"view", "t3-code-read-namespaced"}
    expected = {name: set(read) for name in (namespaces | BUILT_IN) - PRIVATE - GROK - MAILBOX}
    expected["t3-code-agents"] = read | {"admin"}
    expected["t3-code"] = read | {"t3-code-delete-pods"}
    assert bound == expected
    [rule] = one("ClusterRole", "t3-code-read-namespaced")["rules"]
    assert rule["verbs"] == ["get", "list", "watch"]
    assert "" not in rule["apiGroups"]


def test_the_box_restarts_its_browser_and_does_nothing_else_in_its_namespace():
    # Deleting the pod is enough for a restart. exec would run commands beside
    # the profile, and a write on the Deployment could mount the pull secret.
    role = one("Role", "t3-code-delete-pods")
    assert role["metadata"]["namespace"] == "t3-code"
    assert role["rules"] == [{"apiGroups": [""], "resources": ["pods"], "verbs": ["delete"]}]
    binding = one("RoleBinding", "t3-code-delete-pods")
    assert binding["metadata"]["namespace"] == "t3-code" and binding["subjects"] == [BOX]
    assert "delete pod -l app=$BROWSER" in files()["box.md"]


def test_private_data_is_out_of_network_reach():
    internet, nodes, dns, clients, browser = one("NetworkPolicy", "t3-code")["spec"]["egress"]
    # An allow list: the internet, the nodes on three ports, cluster DNS,
    # labelled namespaces and the browser's MCP port.
    assert internet == INTERNET
    # The API, AdGuard and Traefik's hostPort; not Talos apid (50000), etcd
    # (2379) or the kubelet (10250).
    assert len(node_rule(nodes, [("TCP", 6443), ("TCP", 53), ("UDP", 53), ("TCP", 443)])) == len(NODES)
    assert dns == DNS
    assert clients == {"to": [{"namespaceSelector": {"matchLabels": {CLIENT: "true"}}}]}
    assert browser == {"to": [{"podSelector": {"matchLabels": {"app": "t3-code-browser"}}}],
                       "ports": [{"protocol": "TCP", "port": 8931}]}


def test_only_these_namespaces_admit_the_box():
    # A tenant namespace sets the label in the tenant's repository.
    labelled = {row["metadata"]["name"] for row in everything() if row["kind"] == "Namespace"
                and CLIENT in (row["metadata"].get("labels") or {})}
    assert labelled == {"t3-code-agents", "traefik", "monitoring", "postgresql", "tahta"}


def test_the_agents_run_without_root_on_their_subscriptions():
    container = pod()["containers"][0]
    assert container["securityContext"] == {
        "runAsNonRoot": True, "runAsUser": 1000, "runAsGroup": 1000,
        "allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}
    # A key here would take the place of a sign-in.
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY",
                "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY",
                "ANTIGRAVITY_API_KEY"} & set(env(container))


def agents():
    return build(SANDBOX)


def test_sandbox_memory_is_requested_at_least_by_half_and_capped():
    limits = one("LimitRange", "t3-code-agents", SANDBOX)["spec"]["limits"]
    assert len(limits) == 1 and limits[0]["type"] == "Container"
    assert limits[0]["maxLimitRequestRatio"] == {"memory": "2"}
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
    hard = one("ResourceQuota", "t3-code-agents", SANDBOX)["spec"]["hard"]
    assert {"requests.memory", "limits.memory", "requests.cpu", "requests.ephemeral-storage", "limits.ephemeral-storage",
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


def test_sandbox_claims_use_only_a_class_that_deletes_its_disk():
    classes = storage_classes()
    # The NAS classes in Git, so the scan sees the chart values.
    assert classes["freenas-iscsi-csi"] == classes["freenas-nfs-csi"] == "Retain"
    assert classes["freenas-iscsi-csi-delete"] == "Delete"
    # A deleted claim on a Retain class leaves its volume on the NAS, outside
    # the quota; each such class, added later too, gets 0 claims here.
    hard = one("ResourceQuota", "t3-code-agents", SANDBOX)["spec"]["hard"]
    for name, policy in classes.items():
        key = f"{name}.storageclass.storage.k8s.io/persistentvolumeclaims"
        if policy == "Delete":
            assert key not in hard, name
        else:
            assert hard.get(key) == "0", name
    assert "freenas-iscsi-csi-delete" in files()["box.md"]


def only_rule(groups, versions, operations, resources):
    """The whole matchConstraints of a policy: one rule, no selector and no exclusion."""
    return {"resourceRules": [{"apiGroups": groups, "apiVersions": versions,
                               "operations": operations, "resources": resources}]}


def test_sandbox_pods_stay_off_the_host_and_the_nas():
    namespace = one("Namespace", "t3-code-agents", SANDBOX)
    assert namespace["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "baseline"
    assert namespace["metadata"]["annotations"]["kustomize.toolkit.fluxcd.io/prune"] == "disabled"
    # Same egress as the box itself, without the rule for the box's browser.
    policy = one("NetworkPolicy", "t3-code-agents-egress", SANDBOX)
    assert policy["spec"]["policyTypes"] == ["Egress"]
    assert policy["spec"]["egress"] == one("NetworkPolicy", "t3-code")["spec"]["egress"][:4]
    # Every pod, whatever labels the box gives it: no label opts out.
    assert policy["spec"]["podSelector"] == {}
    assert [row["metadata"]["name"] for row in agents() if row["kind"] == "NetworkPolicy"] == [
        "t3-code-agents-egress"]
    volumes = one("ValidatingAdmissionPolicy", "t3-code-agents-volumes", SANDBOX)["spec"]
    assert volumes["matchConstraints"] == only_rule([""], ["v1"], ["CREATE", "UPDATE"], ["pods"])
    assert "matchConditions" not in volumes
    # No nfs, iscsi, hostPath or csi.
    [validation] = volumes["validations"]
    assert validation["expression"] == (
        "!has(object.spec.volumes) || object.spec.volumes.all(v, "
        "has(v.configMap) || has(v.secret) || has(v.emptyDir) || has(v.projected) || "
        "has(v.downwardAPI) || has(v.persistentVolumeClaim) || has(v.ephemeral))")


# Only Flux and the namespace controller write the guarded kinds in
# t3-code-agents.
WRITERS = ["system:serviceaccount:flux-system:kustomize-controller",
           "system:serviceaccount:kube-system:namespace-controller"]


def only_flux_may_write(policy):
    [condition] = policy["spec"]["matchConditions"]
    writers = ", ".join(f'"{name}"' for name in WRITERS)
    assert condition["expression"] == f"!(request.userInfo.username in [ {writers}])"


def test_nobody_but_flux_touches_the_network_policy():
    policy = one("ValidatingAdmissionPolicy", "t3-code-agents-network-policy", SANDBOX)
    assert policy["spec"]["matchConstraints"] == only_rule(
        ["networking.k8s.io"], ["*"], ["CREATE", "UPDATE", "DELETE"], ["networkpolicies", "ingresses"])
    only_flux_may_write(policy)
    assert policy["spec"]["validations"] == [{"expression": "false", "message": policy["spec"]["validations"][0]["message"]}]
    for name in ("t3-code-agents-volumes", "t3-code-agents-priority", "t3-code-agents-network-policy",
                 "t3-code-agents-controller-kinds", "t3-code-agents-services"):
        assert one("ValidatingAdmissionPolicy", name, SANDBOX)["spec"]["failurePolicy"] == "Fail"
        binding = one("ValidatingAdmissionPolicyBinding", name, SANDBOX)
        assert binding["spec"]["policyName"] == name
        assert binding["spec"]["validationActions"] == ["Deny"]
        assert binding["spec"]["matchResources"]["namespaceSelector"] == {
            "matchLabels": {"kubernetes.io/metadata.name": "t3-code-agents"}}


def test_nobody_but_flux_goes_through_controllers_or_publishes_ports():
    # Flux, ESO and cert-manager act with more rights than the box.
    policy = one("ValidatingAdmissionPolicy", "t3-code-agents-controller-kinds", SANDBOX)
    assert policy["spec"]["matchConstraints"] == only_rule(
        ["source.toolkit.fluxcd.io", "source.extensions.fluxcd.io", "kustomize.toolkit.fluxcd.io",
         "helm.toolkit.fluxcd.io", "notification.toolkit.fluxcd.io", "image.toolkit.fluxcd.io",
         "fluxcd.controlplane.io", "external-secrets.io", "generators.external-secrets.io",
         "cert-manager.io", "acme.cert-manager.io"], ["*"], ["CREATE", "UPDATE", "DELETE"], ["*"])
    assert [row["expression"] for row in policy["spec"]["validations"]] == ["false"]
    only_flux_may_write(policy)
    # NodePorts and LoadBalancers answer on the nodes' LAN and Tailscale addresses.
    services = one("ValidatingAdmissionPolicy", "t3-code-agents-services", SANDBOX)
    assert services["spec"]["matchConstraints"] == only_rule([""], ["v1"], ["CREATE", "UPDATE"], ["services"])
    [validation] = services["spec"]["validations"]
    assert validation["expression"] == (
        '(!has(object.spec.type) || object.spec.type == "ClusterIP") && '
        "(!has(object.spec.externalIPs) || size(object.spec.externalIPs) == 0)")
    # No exception: Git holds no other kind of Service either.
    assert "matchConditions" not in services["spec"]
    # The store itself refuses the sandboxes. It serves t3-code, where the
    # box writes no ExternalSecrets and reads no Secrets.
    store = yaml.safe_load((ROOT / "infrastructure/external-secrets/store/cluster-secret-store.yaml")
                           .read_text(encoding="utf-8"))
    [condition] = store["spec"]["conditions"]
    [expression] = condition["namespaceSelector"]["matchExpressions"]
    assert expression["operator"] == "NotIn"
    assert expression["values"] == ["grok-bot", "t3-code-agents"]


def test_sandbox_pods_cannot_evict_other_workloads():
    policy = one("ValidatingAdmissionPolicy", "t3-code-agents-priority", SANDBOX)
    assert policy["spec"]["matchConstraints"] == only_rule([""], ["v1"], ["CREATE"], ["pods"])
    # Controllers create the pods of the box's Deployments and Jobs, so the
    # rule holds for every user.
    assert "matchConditions" not in policy["spec"]
    [validation] = policy["spec"]["validations"]
    assert validation["expression"] == (
        '!has(object.spec.priorityClassName) || object.spec.priorityClassName == "" || '
        'object.spec.priorityClassName == "homelab-batch"')
    batch = [row for row in build("infrastructure") if row["kind"] == "PriorityClass"
             and row["metadata"]["name"] == "homelab-batch"]
    assert len(batch) == 1 and batch[0]["value"] < 0 and batch[0]["preemptionPolicy"] == "Never"


def test_the_box_reads_the_platform_kinds():
    groups = {group for rule in one("ClusterRole", "t3-code-read-namespaced")["rules"]
              for group in rule["apiGroups"]}
    assert {"cilium.io", "tuppr.home-operations.com", "postgresql.cnpg.io", "agents.x-k8s.io"} <= groups


def test_the_browser_runs_outside_the_sandbox():
    # Its pull secret opens every private package of the account, and the box
    # reads the Secrets of t3-code-agents.
    assert not [row["metadata"]["name"] for row in agents()
                if "browser" in row["metadata"]["name"] or row["kind"] in {
                    "Deployment", "Service", "Ingress", "Middleware", "PersistentVolumeClaim",
                    "PersistentVolume", "ExternalSecret", "Secret"}]
    spec = one("Deployment", "t3-code-browser")["spec"]["template"]["spec"]
    assert spec["imagePullSecrets"] == [{"name": "ghcr-pull"}]
    secret = one("ExternalSecret", "ghcr-pull")
    assert secret["metadata"]["namespace"] == "t3-code"
    assert secret["spec"]["target"]["template"]["type"] == "kubernetes.io/dockerconfigjson"
    # The profile's disk follows the claim into this namespace.
    claim = one("PersistentVolumeClaim", "t3-code-browser-data")
    volume = one("PersistentVolume", claim["spec"]["volumeName"])
    assert volume["spec"]["claimRef"] == {"namespace": "t3-code", "name": "t3-code-browser-data"}


def test_the_browser_pod_holds_no_tokens():
    deployment = one("Deployment", "t3-code-browser")
    assert deployment["spec"]["strategy"] == {"type": "Recreate"}
    spec = deployment["spec"]["template"]["spec"]
    assert spec["automountServiceAccountToken"] is False
    assert not spec.get("serviceAccountName") and not spec.get("nodeSelector")
    [container] = spec["containers"]
    assert "envFrom" not in container
    assert {"persistentVolumeClaim", "emptyDir", "configMap"} >= {
        next(key for key in volume if key != "name") for volume in spec["volumes"]}


def test_the_browser_pod_runs_as_an_unprivileged_user():
    spec = one("Deployment", "t3-code-browser")["spec"]["template"]["spec"]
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
    spec = one("Deployment", "t3-code-browser")["spec"]["template"]["spec"]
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
    assert start.index("rm -f /data/profile/SingletonLock") < start.index("node /app/cli.js")


def test_only_the_box_and_traefik_reach_the_browser():
    rules = one("NetworkPolicy", "t3-code-browser")["spec"]["ingress"]
    assert [rule["ports"] for rule in rules] == [[{"protocol": "TCP", "port": 8931}],
                                                 [{"protocol": "TCP", "port": 6080}]]
    box, traefik = (rule["from"] for rule in rules)
    # No namespaceSelector: the box's pod in this namespace, and no pod of the sandbox.
    assert box == [{"podSelector": {"matchLabels": {"app": "t3-code"}}}]
    assert traefik == [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]


def test_the_browser_listeners_check_who_calls_from_loopback():
    # Loopback is inside the pod, past the NetworkPolicy: the MCP server takes
    # only the Host the box uses, websockify only the screen host's Origin.
    start = one("ConfigMap", "browser")["data"]["start.sh"]
    [browser] = one("Deployment", "t3-code-browser")["spec"]["template"]["spec"]["containers"]
    assert '--allowed-hosts "$MCP_HOST"' in start and '"http://$BROWSER_HOST/mcp"' in files()["start.sh"]
    assert env(browser)["MCP_HOST"] == env(pod()["containers"][0])["BROWSER_HOST"] == (
        "t3-code-browser.t3-code.svc.cluster.local:8931")
    assert "--auth-plugin websockify.auth_plugins.ExpectOrigin" in start
    [ingress_host] = [rule["host"] for rule in one("Ingress", "t3-code-browser")["spec"]["rules"]]
    assert '--auth-source "https://$SCREEN_HOST"' in start and env(browser)["SCREEN_HOST"] == ingress_host


def test_the_browser_reaches_only_the_internet_dns_and_traefik():
    # None of the box's reach: no API, no client-labelled namespaces, no pod beside it.
    policy = one("NetworkPolicy", "t3-code-browser-egress")
    assert policy["spec"]["policyTypes"] == ["Egress"]
    internet, dns, traefik, nodes = policy["spec"]["egress"]
    assert internet == INTERNET and dns == DNS
    assert traefik == {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]}
    # The home hosts resolve to the nodes; no API (6443) and no AdGuard (53) for the browser.
    box_nodes = one("NetworkPolicy", "t3-code")["spec"]["egress"][1]
    assert node_rule(nodes, [("TCP", 443)]) == node_rule(
        box_nodes, [("TCP", 6443), ("TCP", 53), ("UDP", 53), ("TCP", 443)])


def test_the_box_and_its_browser_each_have_their_own_policies():
    # NetworkPolicies add up, so the box's wider egress must not select the
    # browser, and each of the two pods carries exactly one of the labels.
    selectors = {row["metadata"]["name"]: row["spec"]["podSelector"] for row in rendered()
                 if row["kind"] == "NetworkPolicy"}
    assert selectors == {
        "t3-code": {"matchLabels": {"app": "t3-code"}},
        "t3-code-browser": {"matchLabels": {"app": "t3-code-browser"}},
        "t3-code-browser-egress": {"matchLabels": {"app": "t3-code-browser"}},
    }
    labels = {row["metadata"]["name"]: row["spec"]["template"]["metadata"]["labels"]
              for row in rendered() if row["kind"] == "Deployment"}
    assert labels == {"t3-code": {"app": "t3-code"}, "t3-code-browser": {"app": "t3-code-browser"}}


def test_the_browser_screen_sits_behind_its_own_sign_in():
    ingress = one("Ingress", "t3-code-browser")
    # The sign-in check needs the cookie, so it runs before the cookie is removed.
    assert ingress["metadata"]["annotations"]["traefik.ingress.kubernetes.io/router.middlewares"] == \
        "t3-code-t3-code-browser-auth@kubernetescrd,t3-code-t3-code-browser-strip-cookie@kubernetescrd"
    backend = ingress["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]
    assert backend == {"name": "t3-code-browser", "port": {"number": 6080}}


def test_the_browser_screen_answers_on_its_home_host():
    host = home("t3-code-browser")
    assert [rule["host"] for rule in one("Ingress", "t3-code-browser")["spec"]["rules"]] == [host]
    auth = one("Middleware", "t3-code-browser-auth")["spec"]["forwardAuth"]
    assert auth["address"] == sign_in_url("t3-code-browser")
    for client in ("local", "tailscale"):
        assert resolve(host, client) == CLUSTER[client], client


def test_the_sign_in_cookie_never_reaches_the_browser_pod():
    # The cookie is valid for every home host, and a page that takes over
    # Chromium could read what arrives at its pod.
    strip = one("Middleware", "t3-code-browser-strip-cookie")
    assert strip["spec"] == {"headers": {"customRequestHeaders": {"Cookie": ""}}}
    middlewares = one("Ingress", "t3-code-browser")["metadata"]["annotations"][
        "traefik.ingress.kubernetes.io/router.middlewares"].split(",")
    assert middlewares.index("t3-code-t3-code-browser-auth@kubernetescrd") < middlewares.index(
        "t3-code-t3-code-browser-strip-cookie@kubernetescrd")


def test_the_tools_on_the_home_volume_are_named_releases():
    start = files()["start.sh"] + files()["setup.sh"]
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
    image = one("ConfigMap", "box-job", SANDBOX)["data"]["image"]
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


# Stands in for kubectl in job.sh. The files sched, phase and exit hold its answers in
# turn, the last one again and again; "error" is an API error, "gone" a missing pod.
# The log stream has always ended before the job.
FAKE_KUBECTL = """
answer() {
  local line; line=$(head -n 1 "$1")
  if [ "$(wc -l < "$1")" -gt 1 ]; then tail -n +2 "$1" > "$1.rest"; mv "$1.rest" "$1"; fi
  case $line in
    error) echo "connection refused" >&2; return 1 ;;
    gone) [[ "$2" == *--ignore-not-found* ]] || { echo "NotFound" >&2; return 1; } ;;
    *) echo "$line" ;;
  esac
}
kubectl() {
  case "$*" in
    *"apply -f -"*) cat > pod.yaml ;;
    *"tar -C /work -xf -"*) cat > /dev/null ;;
    *box-job*) echo image ;;
    *PodScheduled*.status*) answer sched "$*" ;;
    *status.phase*) answer phase "$*" ;;
    *containerStatuses*) answer state "$*" ;;
    *"cat /work/.exit"*) answer exit "$*" ;;
    *"cd /work && find"*) mkdir -p out; echo 42 > out/result; tar -C out -cf - result ;;
  esac
}
jq() { cat; }
sleep() { command sleep 0.3; }
"""


def run_job(tmp_path, *options, sched="True", phase="Running", exit_code="0", state="OOMKilled"):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not installed")
    shebang, rest = files()["job.sh"].split("\n", 1)
    (tmp_path / "job.sh").write_text(f"{shebang}\n{FAKE_KUBECTL}\n{rest}", encoding="utf-8", newline="\n")
    for name, answers in (("sched", sched), ("phase", phase), ("exit", exit_code), ("state", state)):
        (tmp_path / name).write_text("\n".join(answers.split()) + "\n", encoding="utf-8", newline="\n")
    result = subprocess.run([bash, "job.sh", *options, "x", "--", "true"], cwd=tmp_path, capture_output=True, text=True,
                            timeout=60, env={**os.environ, "SANDBOX": "sandbox"})
    return result, (tmp_path / "result").exists()


@pytest.mark.parametrize("options, request_, limit", [
    ([], "2Gi", "4Gi"), (["-m", "6Gi"], "3Gi", "6Gi"), (["-m", "5Gi"], "2.5Gi", "5Gi"), (["-m", "512Mi"], "256Mi", "512Mi")])
def test_a_job_reserves_half_its_memory_on_the_node_with_room_for_the_rest(tmp_path, options, request_, limit):
    result, _ = run_job(tmp_path, *options)
    assert result.returncode == 0, result.stderr
    spec = yaml.safe_load((tmp_path / "pod.yaml").read_text(encoding="utf-8"))["spec"]
    resources = spec["containers"][0]["resources"]
    assert (resources["requests"]["memory"], resources["limits"]["memory"]) == (request_, limit)
    # homelab2 and homelab3 have too little memory for what a job uses above its request.
    assert spec["nodeSelector"] == {"kubernetes.io/hostname": "homelab"}


@pytest.mark.parametrize("answers", [
    {},  # the log stream ended before the job did
    {"sched": "error True"},
    {"exit_code": "error 0", "phase": "error Running"},
])
def test_a_job_outlives_a_failed_api_call(tmp_path, answers):
    result, copied = run_job(tmp_path, **answers)
    assert (result.returncode, copied) == (0, True), result.stderr


@pytest.mark.parametrize("phase, state, said", [
    ("Failed", "OOMKilled", "Failed"), ("Failed", "error", "Failed"), ("gone", "gone", "Gone")])
def test_a_job_says_that_its_pod_died(tmp_path, phase, state, said):
    result, copied = run_job(tmp_path, phase=phase, state=state, exit_code="error")
    assert (result.returncode, copied) == (1, False)
    assert f"job pod job-x ended ({said}) before the command finished" in result.stderr
    assert ("OOMKilled" in result.stdout) == (state == "OOMKilled")


@pytest.mark.parametrize("installed", ["uv", "mise"])
def test_the_box_stops_when_a_tool_cannot_be_downloaded(tmp_path, installed):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not installed")
    node = tmp_path / ".local/node/bin/node"
    node.parent.mkdir(parents=True)
    node.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
    node.chmod(0o755)
    # start.sh sets only -u; `command -v` finds one of the two tools and curl fails.
    installs = files()["setup.sh"].split("\ntools=")[0]
    (tmp_path / "setup.sh").write_text(
        f'set -u\nHOME=.\ncurl() {{ return 7; }}\ncommand() {{ [ "$2" = {installed} ]; }}\n{installs}\necho went on\n',
        encoding="utf-8", newline="\n")
    result = subprocess.run([bash, "setup.sh"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert (result.returncode, result.stdout) == (1, ""), result.stderr


# Stands in for gh and git in git-login.sh: the account "bot" can push to $PUSH and cannot read $HIDDEN.
FAKE_GH = """
gh() {
  echo "gh $*" >> calls.log
  case "$*" in
    "api user "*) echo bot ;;
    "api repos/"*.permissions.push)
      case "$2" in
        "repos/$HIDDEN") return 1 ;;
        "repos/$PUSH") echo true ;;
        *) echo false ;;
      esac ;;
    "api repos/"*) echo "1 owner" ;;
  esac
}
git() { echo "git $*" >> calls.log; }
"""
REPOSITORIES = ["barissekerciler/homelab-infra", "barissekerciler-org/homelab-private"]


def run_git_login(tmp_path, *args, push="", hidden=""):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not installed")
    shebang, rest = files()["git-login.sh"].split("\n", 1)
    (tmp_path / "git-login.sh").write_text(f"{shebang}\n{FAKE_GH}\n{rest}", encoding="utf-8", newline="\n")
    result = subprocess.run([bash, "git-login.sh", *args], cwd=tmp_path, capture_output=True, text=True,
                            timeout=60, env={**os.environ, "PUSH": push, "HIDDEN": hidden})
    return result, (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("args", [[], ["--check"]])
@pytest.mark.parametrize("repo", REPOSITORIES)
@pytest.mark.parametrize("answer, reason", [("push", "can push to"), ("hidden", "cannot read")])
def test_the_box_refuses_an_account_that_can_push(tmp_path, args, repo, answer, reason):
    result, calls = run_git_login(tmp_path, *args, **{answer: repo})
    assert result.returncode == 1
    assert f"refused: bot {reason} {repo};" in result.stderr
    # A refused account is signed out and never named in git's settings; --check changes nothing.
    assert ("gh auth logout --hostname github.com --user bot" in calls) == (not args)
    assert not [call for call in calls if call.startswith("git ")]


def test_the_box_names_the_owner_in_git_after_the_check(tmp_path):
    result, calls = run_git_login(tmp_path)
    assert result.returncode == 0, result.stderr
    checks = [calls.index(f"gh api repos/{repo} --jq .permissions.push") for repo in REPOSITORIES]
    assert max(checks) < calls.index("git config --global user.name owner")


def test_the_check_alone_changes_nothing(tmp_path):
    result, calls = run_git_login(tmp_path, "--check")
    assert result.returncode == 0, result.stderr
    assert calls == ["gh api user --jq .login",
                     *(f"gh api repos/{repo} --jq .permissions.push" for repo in REPOSITORIES)]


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


def test_no_script_of_the_box_needs_root():
    for name, text in files().items():
        assert name.endswith(".md") or not re.search(r"\b(sudo|apt|apt-get)\b", text), name
