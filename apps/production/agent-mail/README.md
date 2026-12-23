# Agent Mail

The mailbox the [Claude Code box](../claude-code/README.md) and the
[Codex box](../codex/README.md) share:
[MCP Agent Mail](https://github.com/Dicklesworthstone/mcp_agent_mail_rust),
upstream's image. The agents write, people read at
https://agent-mail.home.bariss.dev (LAN and Tailscale, GitHub sign-in).

- Both boxes have it as an MCP server and use one project, `/homelab`, as
  `homelab-claude` and `homelab-codex`. Their `box.md` says when to look at
  the inbox and how to reserve a task. A message wakes nobody: the other
  agent sees it the next time it looks.
- Access: the server has no login, so `networkpolicy.yaml` admits only the two
  boxes' pods and Traefik. Names are self-declared: either box could write
  under the other's name, or as the web UI's `HumanOverseer`.
- People only read: the route (`ingress-route.yaml`) passes `GET` under
  `/mail`, without the compose form. The buttons that write stay visible and
  fail.
- Nothing leaves the pod. The web pages load their scripts from public CDNs
  in the reader's browser.
- Data: the iSCSI claim `agent-mail-data`, with the SQLite database, its own
  backup copy and a Git archive of every message. No copy leaves the NAS.
- License: MIT with a rider that gives OpenAI and Anthropic no rights.
