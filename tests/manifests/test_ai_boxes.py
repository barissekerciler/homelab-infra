"""Every box is the Claude Code box under other names: same rights, guards, network and browser."""

import copy
import re

import pytest

import test_claude_code as claude
from adguard_rules import CLUSTER, resolve
from private_values import home


T3 = ("t3-homelab-claude", "t3-homelab-codex", "t3-homelab-antigravity", "t3-homelab-grok", "t3-homelab-opencode")
# Each box and its agents' names on Tahta.
BOXES = {"codex": ("codex",), "antigravity": ("antigravity",), "t3-code": T3}


def app(box):
    return f"apps/production/ai-box/{box}"


def names(box):
    """Claude's names and this box's; the last pair puts the shared browser image back."""
    return [("claude-box-client", f"{box}-box-client"), ("claude-browser", f"{box}-browser"),
            ("claude-agents", f"{box}-agents"), ("claude-code", box), ("homelab-claude-agent", f"homelab-{box}-agent"),
            ("agent-browser.", f"{box}-browser."), (f"/{box}-browser:", "/claude-browser:")]


def renamed(value, pairs):
    if isinstance(value, str):
        for old, new in pairs:
            value = value.replace(old, new)
        return value
    if isinstance(value, list):
        return [renamed(item, pairs) for item in value]
    if isinstance(value, dict):
        return {renamed(key, pairs): renamed(item, pairs) for key, item in value.items()}
    return value


def by_name(rows):
    return {(row["kind"], row["metadata"]["name"]): row for row in rows}


def template(rows, box):
    """The box's pod template, whether its workload is a Deployment or a Sandbox."""
    [spec] = [row["spec"] for (kind, name), row in by_name(rows).items()
              if name == box and kind in ("Deployment", "Sandbox")]
    return spec.get("template") or spec["podTemplate"]


@pytest.mark.parametrize("box", BOXES)
def test_the_sandbox_is_claude_agents_under_another_name(box):
    assert by_name(renamed(claude.build(claude.SANDBOX), names(box))) == by_name(claude.build(app(f"{box}-agents")))


@pytest.mark.parametrize("box", BOXES)
def test_the_box_is_the_claude_code_box_under_another_name(box):
    theirs, ours = renamed(claude.build(claude.APP), names(box)), copy.deepcopy(claude.build(app(box)))
    disks = {row["metadata"]["name"]: row["spec"]["volumeName"] for row in theirs
             if row["kind"] == "PersistentVolumeClaim"}
    theirs = renamed(theirs, [(disks[row["metadata"]["name"]], row["spec"]["volumeName"]) for row in ours
                              if row["kind"] == "PersistentVolumeClaim"])
    pods = [template(rows, box) for rows in (theirs, ours)]
    theirs, ours = by_name(theirs), by_name(ours)
    if box == "t3-code":  # five agents: a larger home, more memory and a key each
        for rows in (theirs, ours):
            disk = rows["PersistentVolumeClaim", f"{box}-home"]["spec"]
            rows["PersistentVolume", disk["volumeName"]]["spec"].pop("capacity")
            disk.pop("resources")
            rows["ExternalSecret", "tahta-key"]["spec"].pop("data")
        for pod in pods:
            pod["spec"]["containers"][0].pop("resources")
        # Its server has a route of its own (test_t3_code.py).
        del ours["Ingress", box], ours["Middleware", f"{box}-https"]
        ours["Service", box]["spec"]["ports"].pop()
        ours["NetworkPolicy", box]["spec"]["ingress"].pop()
        pods[1]["spec"]["containers"][0]["ports"] = [
            row for row in pods[1]["spec"]["containers"][0]["ports"] if row["name"] != "http"]
    if ours.pop(("Sandbox", box), None):
        del theirs["Deployment", box]
    assert set(theirs) == set(ours)
    shared = {"BOX", "SANDBOX", "BROWSER", "BROWSER_HOST", "HOME", "PATH", "TAHTA_PUBLIC_KEY"}
    for rows in (theirs, ours):
        for (kind, name), row in rows.items():
            if kind == "PersistentVolume":
                del row["spec"]["csi"]["volumeAttributes"]["storage.kubernetes.io/csiProvisionerIdentity"]
        del rows["ConfigMap", "box"]["data"]
        rows["Deployment", f"{box}-browser"]["spec"]["template"]["spec"].pop("runtimeClassName", None)
    for pod in pods:
        pod["spec"].pop("runtimeClassName", None)
        [container] = pod["spec"]["containers"]
        container["env"] = {row["name"]: row["value"] for row in container["env"] if row["name"] in shared}
        container["volumeMounts"] = [row for row in container["volumeMounts"] if "subPath" not in row]
    assert set(pods[1]["spec"]["containers"][0]["env"]) == shared
    assert pods[0] == pods[1]
    for key in ours:
        assert theirs[key] == ours[key], key


@pytest.mark.parametrize("box", BOXES)
def test_the_box_reads_and_reaches_what_the_claude_code_box_does_and_not_the_other_boxes(box):
    account = {"kind": "ServiceAccount", "name": box, "namespace": box}
    assert {row["metadata"]["name"]: row["roleRef"]["name"]
            for row in claude.box_bindings("ClusterRoleBinding", account)} == {f"{box}-read": f"{box}-read"}
    bound = {}
    for row in claude.box_bindings("RoleBinding", account):
        assert row["subjects"] == [account], row["metadata"]
        bound.setdefault(row["metadata"]["namespace"], set()).add(row["roleRef"]["name"])
    namespaces = {row["metadata"]["name"] for row in claude.everything() if row["kind"] == "Namespace"}
    read = {"view", f"{box}-read-namespaced"}
    boxes = claude.OTHER_BOXES | {"claude-code", "claude-agents"}
    expected = {name: set(read) for name in
                (namespaces | claude.BUILT_IN) - claude.PRIVATE - claude.GROK - claude.MAILBOX - boxes}
    expected[f"{box}-agents"] = read | {"admin"}
    expected[box] = read | {f"{box}-delete-pods"}
    assert bound == expected
    labelled = {row["metadata"]["name"] for row in claude.everything() if row["kind"] == "Namespace"
                and f"home.bariss.dev/{box}-box-client" in (row["metadata"].get("labels") or {})}
    assert labelled == {f"{box}-agents", "traefik", "monitoring", "postgresql", "tahta"}


@pytest.mark.parametrize("box", ["claude-code", *BOXES])
def test_no_script_of_a_box_needs_root(box):
    for name, text in claude.files(claude.build(app(box))).items():
        assert name.endswith(".md") or not re.search(r"\b(sudo|apt|apt-get)\b", text), name


@pytest.mark.parametrize("box, agents", {"claude-code": ("claude",), **BOXES}.items())
def test_tahta_wakes_the_box_under_its_own_names(box, agents):
    [container] = template(claude.build(app(box)), box)["spec"]["containers"]
    assert claude.env(container)["WAKE_AGENT"] == ",".join(agents)
    for agent in agents:
        assert f"`{agent}`" in claude.files(claude.build(app(box)))["box.md"], agent


@pytest.mark.parametrize("box", BOXES)
def test_the_browser_screen_resolves_to_the_cluster(box):
    host = home(f"{box}-browser")
    ingress = by_name(claude.build(app(box)))["Ingress", f"{box}-browser"]
    assert [rule["host"] for rule in ingress["spec"]["rules"]] == [host]
    for client in ("local", "tailscale"):
        assert resolve(host, client) == CLUSTER[client], client
