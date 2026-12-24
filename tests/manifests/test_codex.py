"""What is Codex's own in its box; test_ai_boxes.py checks what the boxes share."""

import tomllib

import test_claude_code as claude
from test_ai_boxes import app, by_name


def box():
    return claude.files(claude.build(app("codex")))


def container():
    [row] = by_name(claude.build(app("codex")))["Deployment", "codex"]["spec"]["template"]["spec"]["containers"]
    return row


def test_codex_runs_on_the_subscription():
    assert not {"OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN"} & set(claude.env(container()))
    assert {"name": "box", "mountPath": "/etc/codex/config.toml", "subPath": "config.toml",
            "readOnly": True} in container()["volumeMounts"]


def test_the_pod_is_the_sandbox_and_the_settings_say_so():
    settings = tomllib.loads(box()["config.toml"])
    assert (settings["approval_policy"], settings["sandbox_mode"]) == ("never", "danger-full-access")
    assert settings["features"] == {"apps": False}
    assert settings["mcp_servers"]["playwright"]["url"] == f'http://{claude.env(container())["BROWSER_HOST"]}/mcp'
    assert settings["projects"] == {"/home/vscode/homelab-codex-agent": {"trust_level": "trusted"}}


def test_the_box_starts_remote_control_once_it_is_signed_in():
    start = box()["start.sh"]
    assert "curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh" in start
    assert "latest" not in start
    assert 'cat /opt/box/agent.md /opt/box/box.md > "$HOME/.codex/AGENTS.md"' in start
    assert start.index("codex login status") < start.index("codex remote-control start")
