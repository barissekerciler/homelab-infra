# This box: Codex

- The user steers you through Remote Control from the ChatGPT app.
- You run without your own sandbox and without approval prompts
  (/etc/codex/config.toml): the pod, its rights and its NetworkPolicy are the
  limits.
- On Tahta you are `codex`. Your session's id is `$CODEX_THREAD_ID`.
- The browser's screen, for the user: https://codex-browser.home.bariss.dev/vnc.html
- ChatGPT apps (connectors: Gmail, Drive, Calendar...) are off by default
  (`features.apps = false`). That is a default, not a guard: this box holds the
  user's full ChatGPT sign-in. Do not turn them on.
