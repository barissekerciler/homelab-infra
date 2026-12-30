"""The T3 Code box runs five agents behind one server, each under its own name on Tahta."""

import json
import os
import re
import shutil
import subprocess
import tomllib

import pytest

import test_ai_box as ai_box
from adguard_rules import CLUSTER, resolve
from test_tahta import URL


# The agents' names on Tahta, and with the person they belong to, as a wake names them.
AGENTS = ("claude", "codex", "antigravity", "grok-build", "opencode")
WHOLE = tuple(f"{agent}@baris" for agent in AGENTS)
BROWSER = "http://t3-code-browser.t3-code.svc.cluster.local:8931/mcp"
# T3 Code's id of each agent; Grok Build kept the one of the Cursor SDK.
PROVIDERS = dict(zip(WHOLE, ("claudeAgent", "codex", "antigravity", "cursor", "opencode")))


def container():
    [row] = ai_box.pod()["containers"]
    return row


def test_only_traefik_and_t3_connect_lead_to_the_server():
    env = ai_box.env(container())
    assert env["T3CODE_HOST"] == "0.0.0.0"
    assert env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert {port["name"]: port["containerPort"] for port in container()["ports"]} == {"http": 3773, "wake": 8787}
    assert ai_box.one("Service", "t3-code")["spec"]["ports"][1:] == [{"name": "http", "port": 3773, "targetPort": "http"}]
    # The server starts without a T3 account.
    assert "t3 connect" not in ai_box.files()["start.sh"]


def test_the_route_serves_the_lan_and_the_tailnet_over_https():
    ingress = ai_box.one("Ingress", "t3-code")
    # A name under home.bariss.dev, which the Cloudflare tunnel answers with 404.
    [rule] = ingress["spec"]["rules"]
    assert rule["host"] == "t3-code.home.bariss.dev"
    [path] = rule["http"]["paths"]
    assert path["backend"] == {"service": {"name": "t3-code", "port": {"name": "http"}}}
    assert ingress["metadata"]["annotations"] == {
        "traefik.ingress.kubernetes.io/router.entrypoints": "websecure",
        "traefik.ingress.kubernetes.io/router.middlewares": "t3-code-t3-code-https@kubernetescrd",
        "traefik.ingress.kubernetes.io/router.tls": "true"}
    # Traefik's own "wss" for a WebSocket makes T3 Code refuse the paired apps.
    middleware = ai_box.one("Middleware", "t3-code-https")
    assert middleware["spec"] == {"headers": {"customRequestHeaders": {"X-Forwarded-Proto": "https"}}}
    for client in ("local", "tailscale"):
        assert resolve(rule["host"], client) == CLUSTER[client], client


def test_the_agents_come_from_their_vendors():
    start = ai_box.files()["start.sh"]
    for install in ("curl -fsSL https://t3.codes/install.sh | sh",
                    "curl -fsSL https://claude.ai/install.sh | bash",
                    "curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh",
                    "curl -fsSL https://antigravity.google/cli/install.sh | bash",
                    "npm install -g @opencode/cli@2"):
        assert install in start, install


@pytest.mark.skipif(os.name == "nt", reason="needs a Linux shell")
def test_skills_follow_their_makers_while_nobody_works(tmp_path):
    """Every agent gets the newest version, never in the middle of a thread, and keeps the old one if there is none."""
    files = ai_box.files()
    assert "/opt/box/skills.sh" in files["start.sh"]
    home, repo, programs = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    skill = repo / "skills/security-audit"
    for folder in (home / "box", skill, programs):
        folder.mkdir(parents=True)
    script = tmp_path / "skills.sh"
    script.write_text(files["skills.sh"], encoding="utf-8")
    copies = [home / folder / "security-audit" for folder in
              (".claude/skills", ".codex/skills", ".gemini/config/skills", ".config/opencode/skills")]
    # Git takes the test's repository for the maker's and reads no settings from outside.
    env = {"PATH": f"{programs}:{os.environ['PATH']}", "HOME": str(home), "HOSTNAME": "box",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.file://{repo}.insteadOf",
           "GIT_CONFIG_VALUE_0": "https://github.com/cloudflare/security-audit-skill"}

    def publish(**content):
        for old in skill.iterdir():
            old.unlink()
        for name, text in content.items():
            (skill / f"{name}.md").write_text(text, encoding="utf-8")
        for command in (["init", "-q"], ["add", "-A"],
                        ["-c", "user.name=x", "-c", "user.email=x", "commit", "-qm", "x"]):
            subprocess.run(["git", *command], cwd=repo, env=env, check=True)

    def update(threads):
        t3 = programs / "t3"
        t3.write_text(f"#!/bin/bash\n{threads}\n", encoding="utf-8")
        t3.chmod(0o755)
        result = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=60)
        assert list((home / ".cache").glob("skills.*")) == []
        found = [{file.stem: file.read_text(encoding="utf-8") for file in copy.iterdir()} for copy in copies]
        assert all(copy == found[0] for copy in found)
        return result.returncode, found[0]

    idle, busy = ("echo '[{\"status\": \"completed\"}, {\"status\": \"%s\"}]'" % status for status in ("failed", "running"))
    first = {"SKILL": "name: security-audit\n", "gone": "1"}
    publish(**first)
    # While the box starts, T3 Code does not answer.
    assert update("echo 'No running T3 Code server'; exit 1") == (0, first)
    second = {"SKILL": "name: security-audit\nnew\n"}
    publish(**second)
    assert update(busy) == (1, first)
    assert update(idle) == (0, second)
    publish(README="moved")
    assert update(idle) == (1, second)
    repo.rename(tmp_path / "away")
    assert update(idle) == (1, second)


def test_every_agent_has_the_browser_and_its_own_mailbox():
    files = ai_box.files()
    codex = tomllib.loads(files["codex.toml"])
    assert codex["mcp_servers"] == {"playwright": {"url": BROWSER},
                                    "tahta": {"url": URL, "bearer_token_env_var": "TAHTA_KEY_CODEX"}}
    assert codex["features"] == {"apps": False} and codex["allow_login_shell"] is False
    assert codex["projects"] == {"/home/vscode/homelab-t3-code-agent": {"trust_level": "trusted"}}
    assert {"name": "box", "mountPath": "/etc/codex/config.toml", "subPath": "codex.toml",
            "readOnly": True} in container()["volumeMounts"]
    assert json.loads(files["grok-mcp.json"])["mcpServers"] == {
        "playwright": {"url": BROWSER},
        "tahta": {"url": URL, "headers": {"Authorization": "Bearer ${env:TAHTA_KEY_GROK}"}}}
    assert json.loads(files["opencode.json"])["mcp"]["servers"] == {
        "playwright": {"type": "remote", "url": BROWSER, "oauth": False},
        "tahta": {"type": "remote", "url": URL, "oauth": False,
                  "headers": {"Authorization": "Bearer {env:TAHTA_KEY_OPENCODE}"}}}
    start = files["start.sh"]
    assert f"tahta={URL}\n" in start
    assert '--header "Authorization: Bearer $TAHTA_KEY_CLAUDE"' in start
    assert '--header "Authorization: Bearer $TAHTA_KEY_ANTIGRAVITY" tahta "$tahta"' in start


def test_a_new_thread_of_claude_and_codex_looks_at_tahta():
    files = ai_box.files()
    look = {"type": "command", "command": "/opt/box/tahta-waiting.sh TAHTA_KEY_CLAUDE", "timeout": 5}
    # Only a new thread: after "resume" and "compact" the agent has heard it.
    assert json.loads(files["claude-managed.json"]) == {
        "hooks": {"SessionStart": [{"matcher": "startup", "hooks": [look]}]}}
    # T3 Code turns hooks off where it needs only a title, so Codex must not pin them on.
    assert tomllib.loads(files["codex-requirements.toml"]) == {"hooks": {
        "managed_dir": "/opt/box",
        "SessionStart": [{"matcher": "startup", "hooks": [
            {**look, "command": "/opt/box/tahta-waiting.sh TAHTA_KEY_CODEX"}]}]}}
    for path, name in (("/etc/claude-code/managed-settings.json", "claude-managed.json"),
                       ("/etc/codex/requirements.toml", "codex-requirements.toml")):
        assert {"name": "box", "mountPath": path, "subPath": name,
                "readOnly": True} in container()["volumeMounts"], path


@pytest.mark.skipif(os.name == "nt", reason="needs a Linux shell")
def test_looking_at_tahta_never_holds_a_thread_up(tmp_path):
    """The key comes from T3 Code or from OpenBao; without one, or without Tahta, nothing is said."""
    script = tmp_path / "look.sh"
    script.write_text(ai_box.files()["tahta-waiting.sh"], encoding="utf-8")
    curl = tmp_path / "curl"

    def look(answer, hears='{"source": "startup"}', **env):
        curl.write_text(f'#!/bin/bash\necho "$@" > {tmp_path}/asked\ncat > {tmp_path}/sent\n{answer}\n', encoding="utf-8")
        curl.chmod(0o755)
        (tmp_path / "asked").unlink(missing_ok=True)
        result = subprocess.run(["bash", str(script), "TAHTA_KEY_CLAUDE"], cwd=tmp_path, capture_output=True,
                                input=hears, text=True, timeout=20, env={"PATH": f"{tmp_path}:{os.environ['PATH']}", **env})
        assert (result.returncode, result.stderr) == (0, "")
        return result.stdout, (tmp_path / "asked").read_text() if (tmp_path / "asked").exists() else ""

    assert look("echo news") == ("", "")
    assert look("exit 28", TAHTA_API_KEY="hand")[0] == ""
    for env in ({"TAHTA_API_KEY": "hand"}, {"TAHTA_KEY_CLAUDE": "hand"}):
        said, asked = look("echo news", **env)
        assert said == "news\n"
        assert f"folder={tmp_path}" in asked and asked.strip().endswith(URL.replace("/mcp/", "/waiting"))
        # Other programs on the box can read a command line.
        assert "hand" not in asked and (tmp_path / "sent").read_text() == "Authorization: Bearer hand\n"

    # Codex does not tell its model which one it is, but tells the hook.
    on = '{"source": "startup", "model": "gpt-6.3-astra"}'
    assert look("echo news", on, TAHTA_API_KEY="hand")[0] == "You run on the model gpt-6.3-astra.\nnews\n"
    # Without Tahta nobody asks for it, and what is no JSON is no reason to say nothing.
    assert look("exit 28", on, TAHTA_API_KEY="hand")[0] == ""
    for hears in ("", "no JSON", '{"model": null}', '{"model": ""}'):
        assert look("echo news", hears, TAHTA_API_KEY="hand")[0] == "news\n", hears


def test_a_restart_keeps_tahta_servers_added_by_hand():
    start = ai_box.files()["start.sh"]
    # Without a key from OpenBao nothing removes or overwrites them.
    assert start.index('if [ -n "${TAHTA_KEY_CLAUDE:-}" ]; then') < start.index("claude mcp remove -s user tahta")
    assert 'keyed "${TAHTA_KEY_GROK:-}" /opt/box/grok-mcp.json .mcpServers.tahta' in start
    assert 'keyed "${TAHTA_KEY_OPENCODE:-}" /opt/box/opencode.json .mcp.servers.tahta' in start
    assert "merge /opt/box/" not in start


def test_every_agent_reads_its_own_name():
    files = ai_box.files()
    assert re.findall(r"^(?!#).*\binstructions ([\w-]+)[ ;]", files["start.sh"], re.M) == list(AGENTS)
    assert "`@NAME@`" in files["agent.md"]
    # Antigravity cuts its instructions off at 24,000 bytes.
    assert len((files["agent.md"] + files["box.md"]).encode()) < 24_000
    # The other agents would read an AGENTS.md in the project as well.
    assert "$dir/AGENTS.md" not in files["start.sh"]


def test_a_wake_opens_a_thread_of_the_agent_that_was_written_to():
    assert ai_box.env(container())["WAKE_AGENT"] == ",".join(WHOLE)
    for agent in AGENTS:
        assert f"`{agent}`" in ai_box.files()["box.md"], agent
    wake = ai_box.files()["wake.sh"]
    assert dict(re.findall(r"^  ([\w@-]+)\) provider=(\w+) ;;$", wake, re.M)) == PROVIDERS
    seed = json.loads(ai_box.files()["t3-settings.json"])["providerInstances"]
    # Claude and Codex are on by default.
    assert {name for name, row in seed.items() if row == {"driver": name, "enabled": True}} == {
        "antigravity", "cursor", "opencode"}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_webhook_takes_only_the_names_of_the_box(tmp_path):
    """A signed wake for one of the names passes, one for another agent does not."""
    script = tmp_path / "check.mjs"
    source = ai_box.files()["wake.mjs"].split("createServer((request")[0]
    script.write_text(source.replace('import { createServer } from "node:http";', "").replace(
        "import { createPublicKey, verify }", "import { createPublicKey, generateKeyPairSync, sign, verify }").replace(
        "x: process.env.TAHTA_PUBLIC_KEY", 'x: pair.publicKey.export({ format: "jwk" }).x').replace(
        "// One name", 'const pair = generateKeyPairSync("ed25519");\n// One name') + """
const ask = (agent, resume = "") => {
  const at = String(Math.floor(Date.now() / 1000));
  const body = JSON.stringify({ type: "agent.wake", data: { agent, resume, text: "hi", name: "x" } });
  const signature = "v1a," + sign(null, Buffer.from(`1.${at}.${body}`), pair.privateKey).toString("base64");
  return check({ "webhook-id": "1", "webhook-timestamp": at, "webhook-signature": signature }, body)?.name ?? null;
};
console.log(JSON.stringify([ask("grok-build@baris/task"), ask("codex@baris"), ask("codex@ann"), ask("codex@baris", "../x")]));
""", encoding="utf-8")
    result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60,
                            env={**os.environ, "WAKE_AGENT": ",".join(WHOLE)})
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["grok-build@baris", "codex@baris", None, None]
