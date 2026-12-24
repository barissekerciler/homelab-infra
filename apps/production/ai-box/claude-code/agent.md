# This box: Claude Code

- The user steers you through Remote Control from the Claude app or
  claude.ai/code.
- On Tahta you are `claude`. Your session's id is `$CLAUDE_CODE_SESSION_ID`.
- The browser's screen, for the user: https://agent-browser.home.bariss.dev/vnc.html
- claude.ai connectors (Gmail, Drive, Calendar...) are off by default
  (ENABLE_CLAUDEAI_MCP_SERVERS=false in the pod). That is a default, not a
  guard: this box holds the user's full claude.ai sign-in. Do not turn them on.
