# External Evidence and QQ End-to-End Capture

Use this flow when local tests and smoke checks already pass, but you still
need proof from a real NapCat or compatible OneBot deployment and a real
framework checkout such as Yunzai, NoneBot, Koishi, GsuidCore, AstrBot, or
KiviBot.

The goal is to keep four artifacts together:

- The real OneBot `self_id` reported by NapCat.
- The real framework root path configured in the scanner.
- A `superbot-evidence` JSON result that passes the external gate.
- A QQ trigger capture showing dispatch traces and the NapCat
  `send_group_msg` or `send_private_msg` action result.

## 1. Start the live service

Start super-bot with `sb run`, the recommended runtime entry point, using the
same stores and tokens that will be used in the deployment. This follows the
same command shape as framework runtime CLIs such as NoneBot `nb run` and
AstrBot `astrbot run`; `superbot-control` remains available as the compatible
lower-level control CLI.

```powershell
$env:SUPERBOT_API_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })
$env:SUPERBOT_ONEBOT_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })
sb run --capabilities .superbot/capabilities.json --policies .superbot/policies.json --scanners .superbot/scanners.json --api-token $env:SUPERBOT_API_TOKEN --onebot-ws --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --scan-on-start --enable-task-orchestrator --require-production-config
```

Production diagnostics reject placeholder tokens such as `change-me`,
`ws-change-me`, `secret`, and `token`; use generated values or another secret
source before running the production gate.

Connect NapCat to the reverse WebSocket endpoint:

```text
ws://127.0.0.1:4612/onebot/v11/ws
```

Use the deployment host in place of `127.0.0.1`; the default NapCat/OneBot URL
shape is `ws://<ip>:4612/onebot/v11/ws`.

Send the OneBot token as one of the supported token forms:

- `Authorization: Bearer <token>`
- `X-SuperBot-Token: <token>`
- `?token=<token>`
- `?access_token=<token>`

In NapCat, configure a reverse WebSocket client with the URL above and put the
same `$env:SUPERBOT_ONEBOT_TOKEN` value in its token/access-token field or in
one of the supported headers. After it connects, use the Web control console's
Connections panel or `GET /api/connections` to copy the real `self_id`.

Record the real QQ account `self_id` shown by NapCat. Do not use the local
smoke identities `superbot-smoke` or `smoke-self` for external acceptance.
Open the Web control console at `http://127.0.0.1:8612/` with the control API
token to watch status, live diagnostics, capabilities, OneBot connections,
traces/logs, policies, and scanners during the capture window. Before sending
the QQ trigger, confirm `GET /api/diagnostics?strict=true&production=true`
returns zero errors and warnings for the running service.

## 2. Configure and scan the real framework root

Configure the scanner with the actual framework checkout path. The root should
be outside this project workspace for production evidence.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8612/api/scanners -Headers @{ "X-SuperBot-Token" = $env:SUPERBOT_API_TOKEN } -ContentType "application/json" -Body '{"framework":"yunzai","root_path":"C:\\bots\\Yunzai","enabled":true}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8612/api/scanners/scan-all -Headers @{ "X-SuperBot-Token" = $env:SUPERBOT_API_TOKEN } -ContentType "application/json" -Body '{}'
```

Confirm that the scan discovers at least one plugin and at least one learned
capability for the expected framework.

## 3. Capture the pre-trigger state

Run the helper once before sending the QQ message. This saves control API
snapshots and prints the matching `superbot-evidence` command. In a source
checkout, `python tools/capture_external_evidence.py ...` is also available as a
compatibility wrapper. Even the pre-trigger capture should declare the real
OneBot `self_id` and real framework root; trigger metadata and NapCat logs are
only required for the post-trigger capture.

```powershell
superbot-capture-evidence --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --expect-onebot-self-id 10000 --expect-framework-root yunzai=C:\bots\Yunzai --output-dir evidence\before
```

`superbot-acceptance commands` prints equivalent generated commands named
`capture_before` and `capture_after`. Its default layout writes the baseline to
`.superbot/acceptance/before/`, the post-trigger capture to
`.superbot/acceptance/after/`, and the summary checked by
`superbot-acceptance verify --require-capture-summary` to
`.superbot/acceptance/after/capture-summary.json`.
The generated post-trigger `capture_after` command includes
`--wait-for-capture-ok --wait-deadline 30 --wait-interval 2`, so it polls until
the live snapshots and capture checks pass, or records each failed attempt in
`wait-attempts.json` when the deadline expires.
When `--napcat-action-log` is supplied, it also prints a
`napcat_action_log_baseline` copy command. Run that copy command before sending
the QQ trigger so the post-trigger capture can require new raw-log send action
evidence with `--baseline-napcat-action-log`.

Keep the generated files:

- `connections.json`
- `scanners.json`
- `scan_all.json`
- `capabilities.json`
- `traces.json`
- `capture-summary.json`
- `capture-report.md`

When `--run-gate` creates or you manually save `superbot-evidence.json`, that
gate output keeps only a redacted audit summary under `evidence.traces`. The
raw `traces.json` snapshot saved by this capture helper is still raw audit data
from `/api/traces?redacted=false`; keep it with the rest of the acceptance
evidence and treat it as sensitive.

The helper's top-level `ok` only stays `true` when the declared expectations are
also satisfied. For example, every `--expect-onebot-self-id` must be visible,
every `--expect-framework-root` must match scanner config and produce live scan
output, post-trigger captures must contain dispatch, bridge, send/delivery trace
evidence tied together by one `dispatch_id`, and a
provided raw NapCat action log must contain `send_group_msg` or
`send_private_msg`. A capture with no declared self_id, framework root, trigger
metadata, or NapCat log is only a snapshot and fails the external capture gate.

## 4. Trigger QQ dispatch

From QQ, send a message that maps to one discovered capability. Record:

- Message text.
- QQ group ID or private user ID.
- The sending user ID.
- The selected capability, if known.
- Any confirmation reply if the capability requires confirmation.

In NapCat, save the OneBot action log around the trigger. The acceptance record
must include the action and response for `send_group_msg` or
`send_private_msg`. A screenshot is acceptable if the raw log cannot be
exported, but raw JSON is better. Pass screenshot paths with
`--napcat-action-screenshot <path>`; the helper checks that each screenshot file
exists, is a normal file, and is non-empty, then records it for human review.
When a raw log path is passed to `--napcat-action-log`,
`superbot-capture-evidence` checks that the file exists, is readable, and
contains `send_group_msg` or `send_private_msg`. Parseable
JSON/JSONL action records are also checked for a successful `status` or
`retcode`, and when `--qq-group-id` or `--qq-user-id` is supplied the same send
record must also match the captured trigger target.
If you can access the raw log file before triggering QQ, copy it first:

```powershell
New-Item -ItemType Directory -Force evidence\before | Out-Null
Copy-Item -LiteralPath C:\captures\napcat-send-group-msg.json -Destination evidence\before\napcat-action-log.baseline.json -Force
```

Passing that copy as `--baseline-napcat-action-log` makes old matching log
records insufficient; the capture gate then requires a new send action absent
from the baseline.

## 5. Capture the post-trigger state

Run the helper again after the QQ message and include trigger metadata. If you
saved a NapCat log file, point `--napcat-action-log` at it. Pass the pre-trigger
`traces.json` as `--baseline-traces` so the capture gate can prove dispatch,
bridge, and send/delivery traces were added by this trigger instead of inherited
from an older run.
The post-trigger gate also requires a rendered bridge command, a selected
capability in bridge traces, trigger/bridge/delivery evidence sharing one
`dispatch_id`, and a delivery target matching the QQ group or private user. Add
`--expect-capability-id <id>` when the acceptance trigger must prove one
specific learned capability was selected.

```powershell
superbot-capture-evidence --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --expect-onebot-self-id 10000 --expect-framework-root yunzai=C:\bots\Yunzai --expect-capability-id yunzai.paint --trigger-message "superbot draw kitten" --qq-group-id 30000 --qq-user-id 20000 --baseline-traces evidence\before\traces.json --napcat-action-log C:\captures\napcat-send-group-msg.json --baseline-napcat-action-log evidence\before\napcat-action-log.baseline.json --napcat-action-screenshot C:\captures\napcat-send-group-msg.png --output-dir evidence\after --wait-for-capture-ok --wait-deadline 30 --wait-interval 2 --run-gate
```

If `superbot-evidence` is not on `PATH`, run the generated gate command from
`capture-report.md` manually and save the output as `superbot-evidence.json`
next to the capture files.

## 6. Acceptance Criteria

The capture is sufficient when all of these are true:

- `superbot-evidence.json` has `ok: true` and `summary.failed: 0`.
- `/api/connections` contains the real NapCat `self_id`.
- `/api/traces` contains `onebot:connection_registered` for that `self_id`.
- The expected framework root exists, matches the enabled scanner config, and
  the live scan reports non-zero `scanned_plugins` and `learned_capabilities`.
- The post-trigger `capture-summary.json` has dispatch-related and send-related
  traces from this trigger. It also has rendered bridge-command traces, selected
  capability traces, trigger/bridge/delivery same-`dispatch_id` closed-loop evidence, and delivery target matches. When `--baseline-traces` is
  provided, the required checks include `new_dispatch_traces_present`,
  `new_send_trace_candidates_present`, `new_bridge_trace_command_rendered`,
  `new_bridge_trace_capability_present`, and
  `new_delivery_trace_target_matches_trigger`, which only pass for traces absent
  from the pre-trigger capture.
- The post-trigger `capture-summary.json` has `capture_ok: true` and an empty
  `capture_failures` list.
- The NapCat action log shows the matching `send_group_msg`/`send_private_msg`
  action result, and final production verify requires this raw log evidence.
  `capture-summary.json` must have `checks.napcat_send_action_present` set to
  `true`. If screenshots were also provided, they are supplementary human-review
  evidence and `checks.napcat_action_screenshots_exist`,
  `checks.napcat_action_screenshots_are_files`, and
  `checks.napcat_action_screenshots_non_empty` must be `true`.
  For structured JSON/JSONL logs paired with trigger target metadata, also
  require `checks.napcat_send_action_success_present` and
  `checks.napcat_send_action_target_matches_trigger` to be `true`; the target
  check requires a successful send record for the same group or private user.
  If `--baseline-napcat-action-log` was provided, also require
  `checks.new_napcat_send_action_present`,
  `checks.new_napcat_send_action_success_present`, and
  `checks.new_napcat_send_action_target_matches_trigger` when target metadata
  is available, so old matching log records cannot satisfy the final evidence.

The capture is not sufficient if it only proves the local control listener is
alive, only uses a smoke WebSocket identity, scans a fixture inside this
workspace without an explicit lab exception, or lacks the NapCat send action
result.
