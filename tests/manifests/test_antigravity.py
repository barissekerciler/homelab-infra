"""What is Antigravity's own in its box; test_ai_boxes.py checks what the boxes share."""

import json

import test_claude_code as claude
from test_ai_boxes import app, by_name, template


def box():
    return claude.files(claude.build(app("antigravity")))


def test_antigravity_runs_on_the_google_account():
    [container] = template(claude.build(app("antigravity")), "antigravity")["spec"]["containers"]
    assert not {"GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTIGRAVITY_API_KEY"} & set(claude.env(container))


def test_the_box_is_a_sandbox_and_its_pods_run_under_gvisor():
    rows = by_name(claude.build(app("antigravity")))
    assert ("Deployment", "antigravity") not in rows
    row = rows["Sandbox", "antigravity"]
    assert row["apiVersion"] == "agents.x-k8s.io/v1beta1"
    # The default leaves a failed pod in place, and the box stays down.
    assert row["spec"]["failedPodPolicy"] == "Recreate"
    # The base's Service carries Tahta's webhook.
    assert row["spec"]["service"] is False
    # Claims from volumeClaimTemplates go with the Sandbox; the home is a claim of its own.
    assert "volumeClaimTemplates" not in row["spec"]
    for pod in (row["spec"]["podTemplate"], rows["Deployment", "antigravity-browser"]["spec"]["template"]):
        assert pod["spec"]["runtimeClassName"] == "gvisor"


def test_a_missing_box_raises_an_alert():
    # No Deployment means no KubeDeploymentReplicasMismatch.
    groups = json.loads((claude.ROOT / "infrastructure/monitoring/alerting/rules.json").read_text(encoding="utf-8"))
    [rule] = [rule for group in groups["groups"] for rule in group["rules"] if rule["uid"] == "antigravity-box-down"]
    assert rule["data"][0]["model"]["expr"] == (
        'absent(kube_pod_status_ready{namespace="antigravity",pod="antigravity",condition="true"} == 1)')


def test_the_box_starts_remote_control_once_it_is_signed_in():
    start = box()["start.sh"]
    assert "curl -fsSL https://antigravity.google/cli/install.sh | bash" in start
    assert start.index("agy login --status") < start.index("agy remote-control serve")


def test_the_pod_is_the_sandbox_and_nothing_asks():
    start = box()["start.sh"]
    for setting in ('toolPermission: "always-proceed"', "allowNonWorkspaceAccess: true",
                    'artifactReviewPolicy: "always-proceed"'):
        assert setting in start
    assert start.index("toolPermission") < start.index("agy remote-control serve")


def test_the_rules_fit_in_one_file():
    # Antigravity cuts a rules file after 24,000 bytes.
    assert 'cat /opt/box/agent.md /opt/box/box.md > "$HOME/.gemini/GEMINI.md"' in box()["start.sh"]
    assert len((box()["agent.md"] + box()["box.md"]).encode()) < 24_000
