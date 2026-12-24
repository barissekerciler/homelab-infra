# Claude Code box

Claude Code runs here 24/7 on the Claude Max subscription. `claude remote-control`
(server mode) dials out to Anthropic. Its sessions appear in the Claude app and
at claude.ai/code under the `homelab` prefix, where new ones can be started too.
What it shares with the other boxes is in [ai-box](../README.md).

- `start.sh` keeps `serve.sh` running in the tmux session `claude`, the terminal
  that the sign-in and first-run questions need.
- `~/.claude/CLAUDE.md` imports `agent.md` and `box.md`. The MCP servers are in
  the user scope, added again at every start.
- `wake.sh` continues a session with `claude -p`, as a copy if the session is
  still open.
- Sessions start in `~/homelab-claude-agent` in the `auto` mode (`CLAUDE_PERMISSION_MODE`).
- Claude Code's own computer use is macOS only; the browser's `vision` clicks
  take its place.
- After a restart Remote Control reconnects the sessions it was serving, but
  only within about four hours; after a longer outage they drop out of the
  Claude app, and their transcripts stay in `~/.claude/projects`.
- The browser's screen: https://agent-browser.home.bariss.dev/vnc.html

## Sign in (once, and again when the login expires)

Remote Control needs the full claude.ai login. API keys and `claude setup-token`
tokens do not work.

```bash
kubectl -n claude-code exec -it deploy/claude-code -- tmux attach -t claude
```

1. In the `claude` screen, pick the Claude subscription login, open the URL,
   approve and paste the code back.
2. Type `/exit`; the box trusts its own folder.
3. Remote Control starts and asks `Enable Remote Control? (y/n)`: answer `y`.
4. Detach with `Ctrl-b d`.

`claude auth status` shows the login state.
