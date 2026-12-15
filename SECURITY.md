# Security

Winfall can move your mouse and type on your keyboard. Treat it accordingly.

- **Dry-run is the default.** Real input requires `--mode drive --live` plus
  typing `DRIVE` to confirm, every run.
- **Risky actions ask first.** Sending, deleting, paying, transferring or
  submitting requires an explicit yes at the prompt. Denied means skipped.
- **Credentials are never typed.** Commands that would type a password, OTP or
  similar secret are refused outright, even with confirmation.
- **Esc twice stops everything** in drive mode; Ctrl+C works everywhere.
- **Keys stay in your environment.** API keys are read from environment
  variables at call time, never written to disk or logs. `winfall doctor`
  prints key *names* and whether they are set — never values.
- **Your screen goes to the model you pick.** While a planner task runs, a
  downscaled screenshot is sent to that provider. Use a local model
  (`--provider ollama:<model>`) if nothing should leave your machine. Do not
  run planner tasks while banking, trading or password managers are visible.
- **No telemetry.** Run logs (`runs/*.jsonl`) stay on your machine and contain
  commands and timings, not screenshots or keys.

Found a vulnerability? Please open a private security advisory on GitHub
instead of a public issue.
