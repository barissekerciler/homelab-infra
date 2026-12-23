"""The Grok bot is admin in one namespace, with the boxes' sandbox guards, and has no rights elsewhere."""

import test_claude_code as claude
from test_codex import by_name, renamed


APP = "apps/production/grok-bot"
BOT = {"kind": "ServiceAccount", "name": "grok-bot", "namespace": "grok-bot"}
NAMES = [("claude-agents", "grok-bot"), ("the box", "the bot")]


def test_the_bot_has_rights_only_in_its_namespace():
    assert claude.box_bindings("ClusterRoleBinding", BOT) == []
    [binding] = claude.box_bindings("RoleBinding", BOT)
    assert binding["metadata"]["namespace"] == "grok-bot"
    assert binding["roleRef"]["name"] == "admin" and binding["subjects"] == [BOT]


def test_the_guards_are_those_of_claude_agents():
    theirs, ours = by_name(renamed(claude.agents(), NAMES)), by_name(claude.build(APP))
    guards = {key for key in theirs if key[0].startswith("ValidatingAdmission")}
    assert guards and guards == {key for key in ours if key[0].startswith("ValidatingAdmission")}
    for key in guards | {("LimitRange", "grok-bot")}:
        assert ours[key] == theirs[key], key
    hard = ours["ResourceQuota", "grok-bot"]["spec"]["hard"]
    assert hard == theirs["ResourceQuota", "grok-bot"]["spec"]["hard"] | {"requests.memory": "6Gi"}
    namespace = ours["Namespace", "grok-bot"]["metadata"]
    assert namespace["labels"] == {"pod-security.kubernetes.io/enforce": "baseline",
                                   "pod-security.kubernetes.io/enforce-version": "latest"}
    assert namespace["annotations"]["kustomize.toolkit.fluxcd.io/prune"] == "disabled"


def test_its_pods_reach_no_other_namespace_but_traefik_and_the_mailbox():
    [policy] = [row for row in claude.build(APP) if row["kind"] == "NetworkPolicy"]
    assert policy["spec"]["podSelector"] == {} and policy["spec"]["policyTypes"] == ["Egress"]
    theirs = [row for row in claude.agents() if row["kind"] == "NetworkPolicy"][0]
    assert policy["spec"]["egress"] == theirs["spec"]["egress"][:3] + [
        {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]},
        {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "agent-mail"}}}],
         "ports": [{"protocol": "TCP", "port": 8765}]},
        {"to": [{"podSelector": {}}]}]
