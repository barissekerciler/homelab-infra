"""The Grok bot is admin in one namespace, with the guards of the AI box's sandbox, and has no rights elsewhere."""

import test_ai_box as ai_box


APP = "apps/production/grok-bot"
BOT = {"kind": "ServiceAccount", "name": "grok-bot", "namespace": "grok-bot"}


def renamed(value):
    """The sandbox's objects under the bot's name."""
    if isinstance(value, str):
        return value.replace("t3-code-agents", "grok-bot")
    if isinstance(value, list):
        return [renamed(item) for item in value]
    if isinstance(value, dict):
        return {renamed(key): renamed(item) for key, item in value.items()}
    return value


def test_the_bot_has_rights_only_in_its_namespace():
    assert ai_box.box_bindings("ClusterRoleBinding", BOT) == []
    [binding] = ai_box.box_bindings("RoleBinding", BOT)
    assert binding["metadata"]["namespace"] == "grok-bot"
    assert binding["roleRef"]["name"] == "admin" and binding["subjects"] == [BOT]


def test_the_guards_are_those_of_the_sandbox():
    theirs, ours = ai_box.by_name(renamed(ai_box.agents())), ai_box.by_name(ai_box.build(APP))
    guards = {key for key in theirs if key[0].startswith("ValidatingAdmission")}
    assert guards and guards == {key for key in ours if key[0].startswith("ValidatingAdmission")}
    for key in guards:
        assert ours[key] == theirs[key], key
    # Only the sandbox may reserve less memory than its limit, under a cap on the limits.
    [ours_range], [theirs_range] = (rows["LimitRange", "grok-bot"]["spec"]["limits"] for rows in (ours, theirs))
    assert ours_range == theirs_range | {"maxLimitRequestRatio": {"memory": "1"}}
    hard, sandbox = (rows["ResourceQuota", "grok-bot"]["spec"]["hard"] for rows in (ours, theirs))
    assert hard | {"limits.memory": sandbox["limits.memory"]} == sandbox | {
        "requests.memory": "6Gi", "limits.ephemeral-storage": "50Gi"}
    namespace = ours["Namespace", "grok-bot"]["metadata"]
    assert namespace["labels"] == {"pod-security.kubernetes.io/enforce": "baseline",
                                   "pod-security.kubernetes.io/enforce-version": "latest"}
    assert namespace["annotations"]["kustomize.toolkit.fluxcd.io/prune"] == "disabled"


def test_its_pods_reach_no_other_namespace_but_traefik_and_the_mailbox():
    [policy] = [row for row in ai_box.build(APP) if row["kind"] == "NetworkPolicy"]
    assert policy["spec"]["podSelector"] == {} and policy["spec"]["policyTypes"] == ["Egress"]
    theirs = [row for row in ai_box.agents() if row["kind"] == "NetworkPolicy"][0]
    assert policy["spec"]["egress"] == theirs["spec"]["egress"][:3] + [
        {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}]},
        {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "tahta"}}}],
         "ports": [{"protocol": "TCP", "port": 8765}]},
        {"to": [{"podSelector": {}}]}]
