"""The Codex box is the Claude Code box under other names, with a sandbox of its own."""

import copy
import re
import tomllib

import test_claude_code as claude
from adguard_rules import CLUSTER, resolve
from private_values import home


APP = "apps/production/codex"
SANDBOX = "apps/production/codex-agents"
BOX = {"kind": "ServiceAccount", "name": "codex", "namespace": "codex"}
CLIENT = "home.bariss.dev/codex-box-client"
# Claude's names and Codex's; the last pair puts the shared browser image back.
NAMES = [("claude-box-client", "codex-box-client"), ("claude-browser", "codex-browser"),
         ("claude-agents", "codex-agents"), ("claude-code", "codex"), ("Claude Code box", "Codex box"),
         ("agent-browser.", "codex-browser."), (".claude", ".codex"),
         ("mailbox-key-claude", "mailbox-key-codex"),
         ("/codex-browser:", "/claude-browser:")]


def renamed(value, names=NAMES):
    if isinstance(value, str):
        for old, new in names:
            value = value.replace(old, new)
        return value
    if isinstance(value, list):
        return [renamed(item, names) for item in value]
    if isinstance(value, dict):
        return {renamed(key, names): renamed(item, names) for key, item in value.items()}
    return value


def by_name(rows):
    return {(row["kind"], row["metadata"]["name"]): row for row in rows}


def code(script):
    return [line for line in script.splitlines() if not line.strip().startswith("#")]


def one(kind, name):
    return by_name(claude.build(APP))[kind, name]


def box():
    return one("ConfigMap", "codex-box")["data"]


def test_the_sandbox_is_claude_agents_under_another_name():
    assert by_name(renamed(claude.build("apps/production/claude-agents"))) == by_name(claude.build(SANDBOX))


def test_the_box_is_the_claude_code_box_under_another_name():
    theirs, ours = renamed(claude.build(claude.APP)), copy.deepcopy(claude.build(APP))
    disks = {row["metadata"]["name"]: row["spec"]["volumeName"] for row in theirs
             if row["kind"] == "PersistentVolumeClaim"}
    theirs = renamed(theirs, [(disks[row["metadata"]["name"]], row["spec"]["volumeName"]) for row in ours
                              if row["kind"] == "PersistentVolumeClaim"])
    theirs, ours = by_name(theirs), by_name(ours)
    assert set(theirs) == set(ours)
    for rows in (theirs, ours):
        for (kind, name), row in rows.items():
            if kind == "PersistentVolume":
                del row["spec"]["csi"]["volumeAttributes"]["storage.kubernetes.io/csiProvisionerIdentity"]
        settings = rows["ConfigMap", "codex-box"]["data"]
        rows["ConfigMap", "codex-box"]["data"] = {
            "packages.txt": settings["packages.txt"], "mise-tools.txt": settings["mise-tools.txt"],
            "git-login.sh": code(settings["git-login.sh"]), "job.sh": code(settings["job.sh"])}
        screen = rows["ConfigMap", "codex-browser"]["data"]
        screen["start.sh"] = code(screen["start.sh"])
        spec = rows["Deployment", "codex"]["spec"]["template"]["spec"]
        del spec["hostname"], spec["containers"][0]["env"], spec["containers"][0]["volumeMounts"]
    for key in ours:
        assert theirs[key] == ours[key], key


def test_the_box_reads_and_reaches_what_the_claude_code_box_does_and_not_its_namespaces():
    assert {row["metadata"]["name"]: row["roleRef"]["name"]
            for row in claude.box_bindings("ClusterRoleBinding", BOX)} == {"codex-read": "codex-read"}
    bound = {}
    for row in claude.box_bindings("RoleBinding", BOX):
        assert row["subjects"] == [BOX], row["metadata"]
        bound.setdefault(row["metadata"]["namespace"], set()).add(row["roleRef"]["name"])
    namespaces = {row["metadata"]["name"] for row in claude.everything() if row["kind"] == "Namespace"}
    read = {"view", "codex-read-namespaced"}
    expected = {name: set(read) for name in
                (namespaces | claude.BUILT_IN) - claude.PRIVATE - claude.GROK - claude.MAILBOX - {"claude-code", "claude-agents"}}
    expected["codex-agents"] = read | {"admin"}
    expected["codex"] = read | {"codex-delete-pods"}
    assert bound == expected
    labelled = {row["metadata"]["name"] for row in claude.everything() if row["kind"] == "Namespace"
                and CLIENT in (row["metadata"].get("labels") or {})}
    assert labelled == {"codex-agents", "traefik", "monitoring", "postgresql", "agent-mail"}


def test_codex_runs_on_the_subscription_and_is_named_in_the_app():
    spec = one("Deployment", "codex")["spec"]["template"]["spec"]
    assert spec["hostname"] == "homelab-codex-agent"
    [container] = spec["containers"]
    env = {row["name"] for row in container["env"]}
    assert not {"OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN"} & env
    assert {"name": "box", "mountPath": "/etc/codex/config.toml", "subPath": "config.toml",
            "readOnly": True} in container["volumeMounts"]


def test_the_pod_is_the_sandbox_and_the_settings_say_so():
    settings = tomllib.loads(box()["config.toml"])
    assert (settings["approval_policy"], settings["sandbox_mode"]) == ("never", "danger-full-access")
    assert settings["features"] == {"apps": False}
    url = settings["mcp_servers"]["playwright"]["url"]
    start = one("ConfigMap", "codex-browser")["data"]["start.sh"]
    assert re.findall(r"--allowed-hosts (\S+)", start) == [url.removeprefix("http://").removesuffix("/mcp")]
    [(folder, project)] = settings["projects"].items()
    assert project == {"trust_level": "trusted"}
    assert f'dir="$HOME/{folder.removeprefix("/home/vscode/")}"' in box()["start.sh"]


def test_the_box_starts_remote_control_once_it_is_signed_in():
    start = box()["start.sh"]
    assert "curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh" in start
    assert "latest" not in start
    assert 'install -m 0644 /opt/box/box.md "$HOME/.codex/AGENTS.md"' in start
    assert start.index("codex login status") < start.index("codex remote-control start")
    rules = box()["box.md"]
    assert "delete pod -l app=codex-browser" in rules and "freenas-iscsi-csi-delete" in rules


def test_the_browser_screen_resolves_to_the_cluster():
    host = home("codex-browser")
    assert [rule["host"] for rule in one("Ingress", "codex-browser")["spec"]["rules"]] == [host]
    for client in ("local", "tailscale"):
        assert resolve(host, client) == CLUSTER[client], client
