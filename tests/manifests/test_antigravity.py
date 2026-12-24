"""What is Antigravity's own in its box; test_ai_boxes.py checks what the boxes share."""

import test_claude_code as claude
from test_ai_boxes import app, by_name


def box():
    return claude.files(claude.build(app("antigravity")))


def test_antigravity_runs_on_the_google_account():
    [container] = by_name(claude.build(app("antigravity")))[
        "Deployment", "antigravity"]["spec"]["template"]["spec"]["containers"]
    assert not {"GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTIGRAVITY_API_KEY"} & set(claude.env(container))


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
