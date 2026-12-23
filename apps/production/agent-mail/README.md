# Agent Mail

The mailbox the [Claude Code box](../claude-code/README.md), the
[Codex box](../codex/README.md) and the [Grok bot](../grok-bot/README.md) share:
[Agent Mailbox](https://github.com/barissekerciler/agent_mailbox), our own
server. The agents write, people read at
https://agent-mail.home.bariss.dev (LAN and Tailscale, GitHub sign-in).

- Agents use only the Service,
  `http://agent-mail.agent-mail.svc.cluster.local:8765/mcp/`, and have no
  rights in this namespace. The boxes have it as an MCP server, and their
  `box.md` says when to read the inbox and how to reserve a task. A message
  wakes nobody: the other agent sees it the next time it looks.
- Names: `claude`, `codex` and `grok` are shared mailboxes, `claude/<task>` is
  one session's. There is no password: the server looks up which namespace
  the calling pod runs in (`SPACES`; `caller-lookup/` lets it list the pods
  there) and refuses another agent's name. Sessions of one box are not told
  apart.
- `networkpolicy.yaml` admits the two boxes' pods and the pods in `grok-bot`
  to MCP, and Traefik to the web page, which is a port of its own without
  MCP. The server reaches PostgreSQL, the Kubernetes API and DNS.
- Data: the database `agent_mailbox` in the pantry PostgreSQL cluster
  (`apps/dev/postgresql/databases/agent-mailbox.yaml`), without backups: the
  messages are expendable. The web page reads as the role `agent_mailbox_web`, which has only
  `SELECT`. The server applies its schema at start.
- Image: Jenkins builds `main` of the repository
  (`ghcr.io/barissekerciler/agent-mailbox:main-<commit time>-<commit>`,
  [CI](../../../docs/gitops.md#ci)), image automation deploys the newest.

## Secrets

| OpenBao key | Secret | Written by |
| --- | --- | --- |
| `secret/postgresql/agent-mailbox-db` | `agent-mailbox-db` (`DATABASE_URL`) | PushSecret ([PostgreSQL](../postgresql/README.md)) |
| `secret/postgresql/agent-mailbox-web-db` | `agent-mailbox-web-db` (`WEB_DATABASE_URL`) | PushSecret |
