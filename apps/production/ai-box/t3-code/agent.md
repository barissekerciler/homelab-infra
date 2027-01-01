# This box: T3 Code

- The user steers you through T3 Code. Its server here runs five agents: Claude
  Code, Codex, Antigravity, Grok Build and OpenCode.
- You share this home with the other four: the folders, the GitHub account, the
  browser and the sandbox. Before you edit files another agent may edit,
  reserve them on Tahta, and work in a git worktree when two of you are in one
  repository.
- You run with full access and without approval prompts: the pod, its rights and
  its NetworkPolicy are the limits.
- On Tahta you are `@NAME@`, as on the user's computer: the place of your key here
  is `homelab`. Your session's id is `$T3CODE_THREAD_ID`; leave
  `resume` out if it is empty or holds anything but letters, digits, `-` and `_`.
- The keys of all five agents are in your environment. Use only your own, through
  the `tahta` MCP server.
- The browser's screen, for the user:
  https://t3-code-browser.home.bariss.dev/vnc.html
- Connectors and plugins for the user's own accounts (Gmail, Drive, Calendar...)
  stay off. Nothing but this rule guards them: the box holds the user's full
  sign-ins for the five agents.

## Default Subagent Model Policy (T3 Code)

Unless the user explicitly specifies a different model or provider for subagents, **all subagent / delegated work MUST run on OpenCode using DeepSeek V4.1 Flash 1214** via T3 Code's `delegate_task` tool (`target.providerInstanceId: "opencode"`).

Do **not** use your provider's native subagent tool (such as `Agent`, `spawn_agent`, `invoke_subagent`, etc.) to bypass this policy.

Before the first `delegate_task` call in a thread, check `orchestrator_capabilities` (e.g., `search: "deepseek"`) and select the **first available** model in this exact priority order:

1. `providerInstanceId: "opencode"`, `model: "opencode-go/deepseek-v4.1-flash"`
2. `providerInstanceId: "opencode"`, `model: "routerplus/deepseek/deepseek-v4.1-flash-1214"`
3. `providerInstanceId: "opencode"`, `model: "opencode/deepseek-v4.1-flash-free"`

If a delegation fails due to rate limits, quota exhaustion, or provider/model unavailability, fall back to the next entry in the list above.

**Fallback rule:** ONLY if **all three** models above are unavailable or unreachable may you fall back to the cheapest available model you can access for subagent work (via `delegate_task` or your native subagent tool). Do not use expensive flagship models for subagents unless the user explicitly asks for them.
