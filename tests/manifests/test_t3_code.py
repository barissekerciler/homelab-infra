"""The T3 Code box runs five agents behind one server, each under its own name on Tahta."""

import json
import os
import re
import shutil
import subprocess
import tomllib

import pytest

import test_claude_code as claude
from adguard_rules import CLUSTER, resolve
from test_ai_boxes import T3, app, by_name
from test_tahta import URL


BROWSER = "http://t3-code-browser.t3-code.svc.cluster.local:8931/mcp"
# T3 Code's id of each agent; Grok Build kept the one of the Cursor SDK.
PROVIDERS = dict(zip(T3, ("claudeAgent", "codex", "antigravity", "cursor", "opencode")))


def box():
    return claude.files(claude.build(app("t3-code")))


def container():
    [row] = by_name(claude.build(app("t3-code")))["Deployment", "t3-code"]["spec"]["template"]["spec"]["containers"]
    return row


def test_only_traefik_and_t3_connect_lead_to_the_server():
    env = claude.env(container())
    assert env["T3CODE_HOST"] == "0.0.0.0"
    assert env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert {port["name"]: port["containerPort"] for port in container()["ports"]} == {"http": 3773, "wake": 8787}
    rows = by_name(claude.build(app("t3-code")))
    assert rows["NetworkPolicy", "t3-code"]["spec"]["ingress"][1:] == [{
        "from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}}}],
        "ports": [{"protocol": "TCP", "port": 3773}]}]
    assert rows["Service", "t3-code"]["spec"]["ports"][1:] == [{"name": "http", "port": 3773, "targetPort": "http"}]
    # The server starts without a T3 account.
    assert "t3 connect" not in box()["start.sh"]


def test_the_route_serves_the_lan_and_the_tailnet_over_https():
    ingress = by_name(claude.build(app("t3-code")))["Ingress", "t3-code"]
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
    middleware = by_name(claude.build(app("t3-code")))["Middleware", "t3-code-https"]
    assert middleware["spec"] == {"headers": {"customRequestHeaders": {"X-Forwarded-Proto": "https"}}}
    for client in ("local", "tailscale"):
        assert resolve(rule["host"], client) == CLUSTER[client], client


def test_the_agents_come_from_their_vendors():
    start = box()["start.sh"]
    for install in ("curl -fsSL https://t3.codes/install.sh | sh",
                    "curl -fsSL https://claude.ai/install.sh | bash",
                    "curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh",
                    "curl -fsSL https://antigravity.google/cli/install.sh | bash",
                    "npm install -g @opencode/cli@2"):
        assert install in start, install


def test_every_agent_has_the_browser_and_its_own_mailbox():
    files = box()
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


def test_a_restart_keeps_tahta_servers_added_by_hand():
    start = box()["start.sh"]
    # Without a key from OpenBao nothing removes or overwrites them.
    assert start.index('if [ -n "${TAHTA_KEY_CLAUDE:-}" ]; then') < start.index("claude mcp remove -s user tahta")
    assert 'keyed "${TAHTA_KEY_GROK:-}" /opt/box/grok-mcp.json .mcpServers.tahta' in start
    assert 'keyed "${TAHTA_KEY_OPENCODE:-}" /opt/box/opencode.json .mcp.servers.tahta' in start
    assert "merge /opt/box/" not in start


def test_every_agent_reads_its_own_name():
    files = box()
    assert re.findall(r"^\{? ?.*\binstructions (t3-homelab-\w+)", files["start.sh"], re.M) == list(T3)
    assert "`@NAME@`" in files["agent.md"]
    # Antigravity cuts its instructions off at 24,000 bytes.
    assert len((files["agent.md"] + files["box.md"]).encode()) < 24_000
    # The other agents would read an AGENTS.md in the project as well.
    assert "$dir/AGENTS.md" not in files["start.sh"]


def test_a_wake_opens_a_thread_of_the_agent_that_was_written_to():
    wake = box()["wake.sh"]
    assert dict(re.findall(r"^  (t3-homelab-\w+)\) provider=(\w+) ;;$", wake, re.M)) == PROVIDERS
    seed = json.loads(box()["t3-settings.json"])["providerInstances"]
    # Claude and Codex are on by default.
    assert {name for name, row in seed.items() if row == {"driver": name, "enabled": True}} == {
        "antigravity", "cursor", "opencode"}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_webhook_takes_only_the_names_of_the_box(tmp_path):
    """A signed wake for one of the names passes, one for another agent does not."""
    script = tmp_path / "check.mjs"
    source = box()["wake.mjs"].split("createServer((request")[0]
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
console.log(JSON.stringify([ask("t3-homelab-grok/task"), ask("t3-homelab-codex"), ask("codex"), ask("t3-homelab-grok", "../x")]));
""", encoding="utf-8")
    result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60,
                            env={**os.environ, "WAKE_AGENT": ",".join(T3)})
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["t3-homelab-grok", "t3-homelab-codex", None, None]
