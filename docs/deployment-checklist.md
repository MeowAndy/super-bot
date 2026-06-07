# Deployment Evidence Checklist

Use this checklist before calling a super-bot deployment production-ready. Keep
the command output as JSON artifacts in your deployment notes or CI logs.

## 0. Production Acceptance Scaffold

The `superbot-acceptance` helper prepares the persistent `.superbot` directory
and prints the exact validation, startup, smoke, external evidence, and
before/after capture commands for a deployment. It does not replace the runtime
production gate; by default its preflight
action delegates to `sb run --validate-config --require-production-config`, the
same runtime path used by production startup. With `--with-scan`, preflight
first runs a one-shot scanner refresh and saves its JSON result. In a source checkout,
`python tools/production_acceptance.py ...` is also available as a compatibility
wrapper.

Prepare stores, owners, scanner config, and an artifact directory:

```powershell
$env:SUPERBOT_API_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })
$env:SUPERBOT_ONEBOT_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })
superbot-acceptance prepare --config-dir .superbot --api-token $env:SUPERBOT_API_TOKEN --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --owner 10000 --scanner-root yunzai=C:\bots\Yunzai
```

Do not reuse placeholder values such as `change-me`, `ws-change-me`, `secret`,
or `token` for production. The production diagnostics gate reports those as
placeholder secrets and `sb run --require-production-config` rejects them.

Preview the production gate before startup and keep the JSON. Add
`--with-scan` when the configured scanner roots are available and preflight
should refresh learned capabilities before validation; it saves the scan result
in the artifact directory, which defaults to `.superbot\acceptance\scan.json`, and
fails if the scan reports an error.

```powershell
superbot-acceptance preflight --config-dir .superbot --api-token $env:SUPERBOT_API_TOKEN --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --owner 10000 --scanner-root yunzai=C:\bots\Yunzai --with-scan --print-json > .superbot\acceptance\preflight.json
```

Print the commands to run during the acceptance window, including pre-trigger
and post-trigger capture commands:

```powershell
superbot-acceptance commands --config-dir .superbot --api-token $env:SUPERBOT_API_TOKEN --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --owner 10000 --scanner yunzai --self-id 10000 --framework-root yunzai=C:\bots\Yunzai --expect-capability-id yunzai.paint --trigger-message "superbot draw kitten" --qq-group-id 30000 --qq-user-id 20000 --napcat-action-log C:\captures\napcat-send-group-msg.json
```

When you want a copy-paste runbook that saves outputs to the expected files,
use the generated `acceptance_steps` in order. Each step names the operator
action, whether it is a long-running command, one-shot command, or manual
NapCat/QQ action, and which artifact files it is expected to create. The same
payload also includes `artifact_commands` with PowerShell redirection for
`preflight.json`, `smoke.json`, `onebot-smoke.json`, `external-evidence.json`,
capture result JSON, and `verify.json` under the artifact directory. When
`--napcat-action-log` is provided, the runbook includes a
`napcat_action_log_baseline` copy step that should run before the QQ trigger;
the generated post-trigger capture then uses `--baseline-napcat-action-log` to
prove the raw send action was added after the baseline.

After the acceptance window, verify the saved JSON artifacts as one gate:

```powershell
superbot-acceptance verify --config-dir .superbot --require-capture-summary
```

Required evidence:

- `.superbot/capabilities.json`, `.superbot/policies.json`, and
  `.superbot/scanners.json` exist before the production process starts.
- The generated startup command includes `--scan-on-start`,
  `--enable-task-orchestrator`, `--onebot-ws`, both tokens, persistent store
  paths, and `--require-production-config`.
- The preflight JSON has `ok` set to `true`. When `--with-scan` is used,
  `.superbot/acceptance/scan.json` also has `ok` set to `true` and contains the
  machine-readable scan summary used before validation.
- Save the generated smoke, OneBot smoke, external evidence, and post-trigger
  capture command outputs in `.superbot/acceptance/` or another deployment
  artifact store. Prefer the generated `artifact_commands` so the expected
  JSON filenames are written consistently. The generated capture layout writes
  `.superbot/acceptance/before/` and `.superbot/acceptance/after/`, and the
  default summary checked by `verify` is
  `.superbot/acceptance/after/capture-summary.json`. The generated
  post-trigger capture waits up to 30 seconds for snapshots and capture checks
  to pass, and records each polling attempt in
  `.superbot/acceptance/after/wait-attempts.json`.
- `superbot-acceptance verify` reports `ok: true`, `summary.failed: 0`, and
  checks `preflight.json`, `smoke.json`, `onebot-smoke.json`,
  `external-evidence.json`, any generated `scan.json`,
  `capture-before-result.json`, `capture-after-result.json`, and the required
  `capture-summary.json`. Its capture-summary checks require declared NapCat
  action evidence: raw logs are required and must pass existence/readability/send-action checks,
  baseline-backed raw logs must pass `new_napcat_*` checks, and screenshots
  are supplementary evidence that must pass existence/file/non-empty checks when declared. Final production
  verification also requires the embedded `superbot-evidence` `gate_result` to
  be present, ok, and have no failed summary or check entries. The standalone
  `capture-summary.json` must match the embedded summary in
  `capture-after-result.json`.

Local readiness can be exercised with:

```powershell
superbot-readiness
```

This command runs the local unit, compile, wheel, editable and wheel-installed
console-entrypoint, `sb run --validate-config`, live `sb run` startup smoke,
lab-acceptance, and optional WebSocket gates and writes machine-readable logs
under `.superbot/readiness/`.

The lab acceptance harness can also be run directly:

```powershell
superbot-lab-acceptance --output-dir .superbot/lab-acceptance/latest --reset-output-dir
```

The harness runs a full local prepare/scan/control/fake-trigger/capture/verify
chain and marks its artifacts with `lab_only: true`. Both readiness and lab
artifacts are useful for automation and regression checks, but they are not
production evidence.

## 1. Runtime Config

Initialize stores without overwriting existing files:

```powershell
superbot-control --init-config .superbot
```

Validate the exact files used by the service with the same production posture
gate that `sb run` uses before a deployment start:

```powershell
sb run --capabilities .superbot/capabilities.json --policies .superbot/policies.json --scanners .superbot/scanners.json --api-token $env:SUPERBOT_API_TOKEN --onebot-ws --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --enable-task-orchestrator --validate-config --strict-validate-config --require-production-config
```

Required evidence:

- `ok` is `true`.
- No diagnostic has `level` set to `error`.
- `summary.warnings` is `0`, because strict validation treats warning
  diagnostics as deployment blockers.
- A control API token is configured.
- A OneBot WebSocket token is configured when the WebSocket transport is enabled.
- Task orchestration and the OneBot reverse WebSocket transport are enabled for
  production starts.
- OneBot WebSocket paths are non-empty, unique, and start with `/`.
- Permission policy owner, whitelist, and blacklist IDs are non-empty strings.
- If `--llm-decision-url` or `SUPERBOT_LLM_DECISION_URL` is used, the URL is an
  `http` or `https` endpoint, the timeout is greater than zero, and validation
  includes `llm_decision_provider_configured`.

Optional LLM decision provider validation:

```powershell
$env:SUPERBOT_LLM_DECISION_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })
sb run --api-token $env:SUPERBOT_API_TOKEN --llm-decision-url http://127.0.0.1:9000/decide --llm-decision-token $env:SUPERBOT_LLM_DECISION_TOKEN --validate-config --strict-validate-config
```

After starting the service with the same `llm_decision_url`, keep live provider
probe evidence:

```powershell
superbot-smoke --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --require-llm-decision-provider --llm-decision-url http://127.0.0.1:9000/decide --llm-decision-token $env:SUPERBOT_LLM_DECISION_TOKEN --llm-decision-smoke-message "superbot draw smoke kitten"
```

Required evidence when enabled:

- `ok` is `true`.
- The provider endpoint is reachable by the runtime environment.
- `superbot-smoke` reports `llm_decision_provider_configured`,
  `llm_decision_provider_reachable`, and
  `llm_decision_provider_decision_usable` as passing checks.
- Provider failures are treated as deployment failures or no-call decisions, not
  as permission bypasses.

## 2. Framework Discovery

Configure scanner roots for each installed framework, then run a one-shot scan:

```powershell
superbot-control --capabilities .superbot/capabilities.json --scanners .superbot/scanners.json --scan-once
```

Required evidence:

- The command exits with code `0`.
- Each enabled scanner has no `error`.
- Expected framework plugins appear in `.superbot/capabilities.json`.
- Operator-managed policy fields remain intact after repeated scans.

## 3. Running Service

Use `sb run` as the recommended production startup entry point, in the same
spirit that NoneBot exposes `nb run` and AstrBot exposes `astrbot run`.
`superbot-control` remains a compatible lower-level control CLI for one-shot
validation, scanner synchronization, config initialization, and direct control
surface operations.

Preview the same production gate before starting the long-running process:

```powershell
sb run --capabilities .superbot/capabilities.json --policies .superbot/policies.json --scanners .superbot/scanners.json --api-token $env:SUPERBOT_API_TOKEN --onebot-ws --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --enable-task-orchestrator --validate-config --require-production-config
```

Start the service with the same stores and tokens:

```powershell
sb run --capabilities .superbot/capabilities.json --policies .superbot/policies.json --scanners .superbot/scanners.json --api-token $env:SUPERBOT_API_TOKEN --onebot-ws --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --scan-on-start --enable-task-orchestrator --require-production-config
```

Required evidence:

- HTTP control listens on the configured host and port.
- OneBot reverse WebSocket listens on a different port.
- The Web control console opens on the control host and shows runtime status,
  learned capabilities, runtime diagnostics, OneBot connections, traces/logs,
  policies, and scanner configuration.
- `GET /api/diagnostics?strict=true&production=true` returns `ok=true`,
  `summary.errors=0`, and `summary.warnings=0` for the running service.
- Weak production posture is rejected before startup when
  `--require-production-config` is enabled.
- Control API token, OneBot WebSocket token, persistent store files,
  task-orchestrator enablement, at least one enabled scanner, at least one
  enabled learned capability, loopback control binding, and high-risk owner
  enforcement all pass the production gate.
- Startup does not print missing optional dependency, port conflict, or config
  validation errors.
- If `--scan-on-start` is used, any scanner error fails startup unless
  `--allow-scan-errors-on-start` was deliberately set for a degraded run.
- Rejected startup does not persist partial successful scan results to the
  capability store.

## 4. NapCat / OneBot Connection

Point NapCat or another OneBot v11 implementation at:

```text
ws://127.0.0.1:4612/onebot/v11/ws
```

Use the deployment host or LAN address in place of `127.0.0.1`; the default
NapCat/OneBot URL shape is `ws://<ip>:4612/onebot/v11/ws`.

Send the configured token as `Authorization: Bearer <token>`,
`X-SuperBot-Token: <token>`, `?token=<token>`, or `?access_token=<token>`.

Required evidence:

- `/api/connections` shows every expected `self_id`.
- Surrounding whitespace in OneBot `self_id` values is ignored, and blank
  `self_id` values are not accepted as connection identities.
- Reconnecting the same `self_id` replaces the old connection.
- `/api/traces` records OneBot lifecycle evidence such as
  `onebot:connection_registered` and `onebot:connection_unregistered`.
- A wrong token is rejected by the WebSocket server.

## 5. Smoke Check

Run a smoke check against the live deployment:

```powershell
superbot-smoke --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --require-control-api-token --require-loopback-control-host --require-task-orchestrator --require-high-risk-owner-policy --require-persistent-stores --require-writable-stores --require-capabilities --require-enabled-capability --require-scanners --require-enabled-scanner --require-clean-scan --require-onebot-connection --expect-delivery-mode superbot_send --expect-owner 10000 --expect-self-id 10000 --expect-scanner yunzai --expect-enabled-scanner yunzai --expect-framework yunzai --expect-enabled-framework yunzai --expect-trace scanner:scan_all_completed
```

Optionally verify the WebSocket endpoint accepts a dedicated smoke connection:

```powershell
superbot-smoke --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --onebot-ws-url ws://127.0.0.1:4612/onebot/v11/ws --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --onebot-self-id "superbot-smoke" --require-onebot-smoke-connection --require-onebot-connection --expect-self-id superbot-smoke --expect-trace onebot:connection_registered
```

Required evidence:

- `ok` is `true`.
- `summary.failed` is `0`.
- Control API token enforcement, loopback-only control binding, task
  orchestration, policy delivery mode, configured owner IDs, high-risk owner
  enforcement, persistent store paths, files, and writability, loaded
  capabilities, enabled capabilities, configured scanners, and specific enabled
  scanner checks all pass when required.
- The live `/api/scanners/scan-all` smoke check reports no scanner errors and
  covers every enabled scanner when `--require-clean-scan` is used.
- Scanner output is not polluted by generated/cache/build artifacts or
  metadata/config-only directories without runtime command declarations.
- `/api/traces` contains the expected audit traces, such as
  `scanner:scan_all_completed` and `onebot:connection_registered`.
  The dashboard uses the default redacted trace view; `redacted=false` requires
  a configured control API token, and `superbot-evidence` plus capture tooling
  use it only when raw trace payloads are required for closed-loop evidence.
- The optional OneBot smoke WebSocket appears in `/api/connections` while it is
  connected when `--require-onebot-smoke-connection` is used.
- The optional smoke connection can satisfy `--require-onebot-connection` and
  `--expect-self-id` in the same smoke run.
- When `--require-llm-decision-provider` is used, the running service reports
  the provider as configured, the provider URL returns JSON, and the decision is
  either a valid no-call or selects an enabled live capability.
- Expected values passed to `--expect-*` options, including policy delivery mode
  and owner IDs, are trimmed, and blank values fail as configuration errors.
- Every expected scanner, enabled scanner, framework, capability, and `self_id`
  check passes.

## 6. External Evidence Gate

Run the external-evidence checker with the real QQ account `self_id` reported by
NapCat or another compatible OneBot implementation, and the real framework
checkout path that should have been scanned:

```powershell
superbot-evidence --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --expect-onebot-self-id 10000 --expect-framework-root yunzai=C:\bots\Yunzai
```

Required evidence:

- `ok` is `true`.
- `summary.failed` is `0`.
- The expected `self_id` is not a reserved smoke identity such as
  `superbot-smoke`.
- `/api/connections` shows the expected real `self_id`.
- `/api/traces` contains `onebot:connection_registered` for that `self_id`.
- The expected framework root exists, is a directory, and matches the enabled
  scanner config for that framework.
- The expected framework root is outside the current workspace unless
  `--allow-workspace-framework-root` was deliberately used for a lab harness.
- The checker's live `/api/scanners/scan-all` result for that framework is not
  skipped, has no `error`, reports at least one scanned plugin, and reports at
  least one learned capability.
- `/api/capabilities` contains capabilities from the expected framework after
  the live scan.
- `/api/traces` contains `scanner:scan_all_completed` evidence for the expected
  framework.

Evidence is insufficient when only the local control listener is visible, when
only the built-in smoke WebSocket identity is connected, when no explicit
framework root was provided, or when a scan completes with zero plugins or zero
learned capabilities.

For a step-by-step capture workflow and optional artifact helper, see
[`external-evidence-capture.md`](external-evidence-capture.md). The helper saves
control API snapshots, builds the matching `superbot-evidence` command, and
summarizes the dispatch, bridge, and delivery traces that should be paired with
the NapCat `send_group_msg` or `send_private_msg` action log. Screenshots are
supplementary human-review evidence only.
Post-trigger
captures require rendered bridge commands, selected capability traces, and a
delivery target that matches the captured QQ group or private user, with the
trigger, bridge, and delivery evidence sharing one `dispatch_id`. Use
`--expect-capability-id <id>` when the acceptance trigger must prove a specific
learned capability was selected. If a raw NapCat log is
provided, require `checks.napcat_send_action_present` to be `true` in
`capture-summary.json`. For structured JSON/JSONL logs paired with QQ target
metadata, also require `checks.napcat_send_action_success_present` and
`checks.napcat_send_action_target_matches_trigger` to be `true`; the target
check requires a successful send record for the same group or private user. If a
pre-trigger action-log baseline is provided, also require the
`new_napcat_send_action_present`, `new_napcat_send_action_success_present`, and
`new_napcat_send_action_target_matches_trigger` checks so old send records do
not satisfy the final gate. The
helper's top-level `ok` fails when any declared
self_id, framework-root, post-trigger dispatch, bridge, delivery-target,
capability, trigger/bridge/delivery same-`dispatch_id` closed-loop, send-trace, raw NapCat log,
or optional screenshot expectation is missing; require `capture_ok: true` and an empty
`capture_failures` list for final artifacts. When `--wait-for-capture-ok` is
used, require `wait.satisfied: true` in `capture-summary.json`; failed polling
attempts are preserved in `wait-attempts.json` for diagnosis. A capture with no declared self_id,
framework root, trigger metadata, NapCat log, or screenshot is only a snapshot
and must not be accepted as external evidence.

## 7. End-to-End Dispatch

From QQ, send a request that maps to a discovered capability.

Required evidence:

- A trace records the LLM or rule decision.
- Permission and confirmation policy decisions are present when applicable.
- A bridge trace records the selected capability and a rendered command without
  literal placeholders such as `{target}`.
- Delivery uses the correct private or group target.
- `superbot-capture-evidence` reports `capture_ok: true` after the trigger.
- If the capture used `--wait-for-capture-ok`, it reports `wait.satisfied: true`
  and keeps `wait-attempts.json` with any pre-success failures.
- The NapCat action log shows the matching `send_group_msg`/`send_private_msg`
  response; final production verify does not accept screenshot-only NapCat
  evidence. Raw logs should pass the `napcat_send_action_present`,
  `napcat_send_action_success_present`, and
  `napcat_send_action_target_matches_trigger` capture checks when structured
  action records and trigger target metadata are available. When a pre-trigger
  action-log baseline is provided, the corresponding `new_napcat_*` checks
  should also pass. Screenshot evidence
  should be passed with `--napcat-action-screenshot <path>` and should pass the
  screenshot existence, file, and non-empty capture checks.
- The downstream framework bot receives the rendered command without literal
  empty slots such as `{target}`.
- Failure cases record rollback or failure traces instead of silently dropping
  the task.

## 8. External Proof Still Required

Local tests and smoke checks cannot replace a real deployment capture. Do not
mark the project complete until the `superbot-evidence` JSON and the QQ
end-to-end dispatch capture show at least one real NapCat or compatible OneBot
connection and one real scanned framework root such as Yunzai or NoneBot.
