# super-bot

[English](README.md) | [简体中文](README.zh-CN.md)

`super-bot` 是一个异步 QQ 机器人编排框架，风格上借鉴 NoneBot。v1.1
方向是面向 LLM 的调度中枢：它可以从外部机器人框架学习能力，判断自然语言请求是否应该调用某个能力，对高风险或不明确的请求做确认，把调用桥接到目标框架，并把结果路由回正确的 QQ 账号和会话。

文档快捷入口：[部署验收清单](docs/deployment-checklist.md) | [外部证据与 QQ 端到端采集](docs/external-evidence-capture.md)

## 目标

- 异步优先的事件处理。
- 基于装饰器的插件 API。
- 协议适配器，把原始协议载荷归一化为通用事件。
- Capability Card 和 JSON 持久化的能力索引。
- 精确触发和保守确认机制，避免误触发高风险能力。
- 可选 HTTP JSON LLM 决策提供方；默认使用确定性的本地匹配。
- 支持从 Yunzai、AstrBot、NoneBot、GSUID Core、Koishi、KiviBot 做源码级插件扫描。
- 确定性的能力学习、同步、版本指纹，以及源码缺失时禁用能力。
- 任务编排，包含状态消息、权限检查、桥接分发、结果投递策略和 Trace 日志。
- OneBot v11 反向 WebSocket 基础能力，支持 `self_id -> connection` 多账号路由。
- 本地 Web 控制台，默认端口 `8612`，用于查看状态、能力、连接、轨迹/日志、策略和扫描器。
- 框架核心没有强制运行时依赖。
- 易测试的 handler、adapter 和验收工具。

## 快速开始

```python
from superbot import SuperBot, on_command, on_message
from superbot.adapters.onebot.v11 import OneBotV11Adapter


@on_command("ping")
async def ping(bot, event):
    await bot.send(event, "pong")


@on_message()
async def echo(bot, event):
    await bot.send(event, event.message.plain_text)


app = SuperBot()
app.register_adapter(OneBotV11Adapter())
```

通过模块级装饰器注册的 handlers 会在创建 `SuperBot` 实例时复制到应用中。请在构造 app 之前注册这些全局装饰器；如果需要完全手动装配，也可以传入显式的 `PluginManager`。

适配器接收协议相关的载荷，并把归一化后的事件送进应用：

```python
await app.feed_event(
    "onebot.v11",
    {
        "post_type": "message",
        "message_type": "private",
        "self_id": 10000,
        "user_id": 20000,
        "message": "ping",
        "raw_message": "ping",
    },
)
```

## 安装

从源码工作区安装核心包：

```powershell
python -m pip install -e .
```

如果从包索引安装：

```powershell
python -m pip install super-bot
```

真实 NapCat 或兼容 OneBot 部署需要反向 WebSocket server，请安装
`onebot-ws` extra：

```powershell
python -m pip install -e ".[onebot-ws]"
# 或从包索引安装：
python -m pip install "super-bot[onebot-ws]"
```

安装后可用的命令入口包括 `sb`、`superbot-control`、`superbot-smoke`、
`superbot-evidence`、`superbot-capture-evidence`、`superbot-acceptance` 和
`superbot-lab-acceptance`、`superbot-readiness`。

## v1.1 任务流

```python
from superbot import CapabilityCard, CapabilityIndex, TriggerGate
from superbot.bridges import CapabilityCall, YunzaiBridge

index = CapabilityIndex([
    CapabilityCard(
        capability_id="image.draw",
        framework="yunzai",
        adapter="yunzai.source",
        commands=["#bnn {prompt}"],
        natural_language_triggers=["画图", "绘图", "出图"],
    )
])

decision = TriggerGate(index).evaluate_text("帮我画图 小猫", session_id="demo")
card = index.get(decision.target_capability)
payload = YunzaiBridge().build(CapabilityCall(card=card, arguments=decision.arguments))
assert payload.payload["command"] == "#bnn 小猫"
```

完整任务编排会按 `trigger -> permission -> bridge -> delivery` 流程执行。启用任务编排后，应用会先尝试把消息交给能力调用流程；如果没有命中能力，再继续走普通插件 handler。

## 可选 LLM 决策提供方

默认情况下，触发判断使用本地确定性匹配。生产环境如果要接入外部 LLM，可以直接配置 OpenAI 兼容的模型供应商，也可以继续使用自定义 HTTP JSON 决策端点。

OpenAI 兼容供应商需要填写 API base、API key 和模型名：

```powershell
sb run --api-token $env:SUPERBOT_API_TOKEN --enable-task-orchestrator --llm-api-base https://api.example.com/v1 --llm-api-key $env:SUPERBOT_LLM_API_KEY --llm-model gpt-5.5
```

也可以使用环境变量 `SUPERBOT_LLM_API_BASE`、`SUPERBOT_LLM_API_KEY`、`SUPERBOT_LLM_MODEL` 和 `SUPERBOT_LLM_PROVIDER_NAME`。如果上游网关支持 OpenAI JSON mode，可以加 `--llm-json-mode`，或设置 `SUPERBOT_LLM_JSON_MODE=true`，让 chat completion 请求带上 `response_format: {"type": "json_object"}`；该选项默认关闭，避免影响已有自定义供应商。Web 控制台现在提供“AI 供应商”面板，可以保存 OpenAI 兼容供应商、开关 JSON 模式、测试连通性，并且只显示脱敏后的 key 预览。保存时密钥输入框留空表示保留旧密钥；如果只是想撤销已保存的密钥，同时保留接口地址、模型编号、超时和结构化输出设置，请点击“清除密钥”。生产验收里的“AI 供应商已配置并测试通过”要求当前供应商类型和当前模型至少有一次成功的“测试模型”记录；只保存配置但没测试不会算通过。启动时传入 `--llm-provider .superbot/llm-provider.json` 后，网页保存的供应商配置会写回该文件，下次 `sb run` 会继续加载。注意：这个 JSON 文件会在本机保存明文 API key，适合本地控制台使用；生产机器请限制文件权限，或优先使用环境变量/系统凭据管理来注入 key。

如果你已经有单独的决策服务，也可以配置 HTTP JSON 端点：

```powershell
sb run --api-token $env:SUPERBOT_API_TOKEN --enable-task-orchestrator --llm-decision-url http://127.0.0.1:9000/decide --llm-decision-token $env:SUPERBOT_LLM_DECISION_TOKEN
```

运行时会发送当前消息、去掉 bot name 后的正文、会话 ID、prefix 状态和已启用能力卡片。服务返回 `should_call`、`target_capability`、`arguments`、`confidence`、`reason`、`confirmation_required` 等字段。返回值会经过安全处理：无效的 capability 会被拒绝，provider 错误不会回退到不安全执行，高风险或策略要求确认的能力仍会被确认 gate 保护。

`--validate-config` 会检查 provider URL、超时和 token 配置。`--strict-validate-config` 会把 warning 当作部署阻断项。

服务启动后，可以要求 smoke 工具对 provider 做一次真实探测：

```powershell
superbot-smoke --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --require-llm-decision-provider --llm-decision-url http://127.0.0.1:9000/decide --llm-decision-token $env:SUPERBOT_LLM_DECISION_TOKEN --llm-decision-smoke-message "superbot draw smoke kitten"
```

这个探测会发送和运行时一致的标准 decision payload；provider 不可达、返回 JSON 不合法、或选择了运行服务中未启用的 capability 时，smoke 会失败。

## 框架扫描与能力学习

`ScannerRegistry` 可以配置多个外部框架根目录，并把扫描结果写入能力索引：

```python
from superbot import CapabilityIndex
from superbot.scanners import ScannerRegistry

index = CapabilityIndex()
registry = ScannerRegistry(index)
registry.configure("nonebot", r"C:\path\to\NoneBot")
result = registry.scan("nonebot")
```

源码扫描器会提取常见命令声明、别名、数组、装饰器参数、命令模板、自然语言触发词和版本指纹。扫描器会忽略生成目录、缓存目录、构建产物和只有 metadata/config 的目录，避免把无效文件学习成能力。

支持的框架包括：

- Yunzai
- AstrBot
- NoneBot
- GSUID Core
- Koishi
- KiviBot

扫描结果会保留操作员管理的字段，例如 enabled 状态、投递模式、确认策略、风险等级和权限配置。源码缺失不会覆盖操作员手动禁用的能力。

Web 控制台提供“框架扫描向导”，对应只读接口 `GET /api/scanners/onboarding`。它会列出支持框架、已配置 root、目录是否存在、是否位于 SuperBot 仓库外、是否已经学习到能力，以及下一步应该保存目录、scan-all 还是启用能力。这个接口不会自动触发扫描，也不会写入能力索引；真正刷新能力仍要点击“扫描全部”或调用 `POST /api/scanners/scan-all`。

## OneBot v11 反向 WebSocket

`OneBotV11Adapter` 内置多账号连接注册表。NapCat 或 BotShepherd 可以连接到同一个反向 WebSocket 地址。默认 NapCat/OneBot URL 形态是 `ws://<ip>:4612/onebot/v11/ws`；本机通常使用：

```text
ws://127.0.0.1:4612/onebot/v11/ws
```

`self_id` 会从 `X-Self-ID` 或事件载荷读取。API 调用会按 `self_id` 路由回对应连接，echo waiter 按连接隔离。连接断开时，等待中的 OneBot API 调用会立即失败，而不是一直等到超时。

Web 控制台提供“NapCat 接入向导”，对应只读接口 `GET /api/onebot/onboarding`。它会展示推荐 URL、NapCat 填写项、token 是否启用、真实 `self_id` 连接数量、smoke 命令和下一步检查清单；响应只使用 `$env:SUPERBOT_ONEBOT_TOKEN` 这类占位，不回显真实 token。

设置 `--onebot-token` 后，客户端需要使用以下任一方式提供 token：

- `Authorization: Bearer <token>`
- `X-SuperBot-Token: <token>`
- `?token=<token>`
- `?access_token=<token>`

自定义 `--onebot-path` 会被 trim、去重，并且必须以 `/` 开头；无效路径会在启动阶段失败。

## 生产启动

推荐的打包启动命令是 `sb run`，和 NoneBot 的 `nb run`、AstrBot 的 `astrbot run` 保持相同的简洁风格。旧的 `superbot-control` 仍作为兼容入口和底层控制 CLI 保留，用于初始化配置、一次性扫描、校验和直接控制服务操作。

第一次部署前，先初始化持久化运行时 store：

```powershell
superbot-control --init-config .superbot
```

初始化器会创建以下文件，并且不会覆盖已经存在的文件：

- `.superbot/capabilities.json`
- `.superbot/policies.json`
- `.superbot/scanners.json`
- `.superbot/llm-provider.json`

生产启动示例：

```powershell
$env:SUPERBOT_API_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })
$env:SUPERBOT_ONEBOT_TOKEN = -join ((48..57 + 65..90 + 97..122) | Get-Random -Count 40 | ForEach-Object { [char]$_ })
sb run --capabilities .superbot/capabilities.json --policies .superbot/policies.json --scanners .superbot/scanners.json --llm-provider .superbot/llm-provider.json --api-token $env:SUPERBOT_API_TOKEN --onebot-ws --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --scan-on-start --enable-task-orchestrator --require-production-config
```

生产诊断会拒绝 `change-me`、`ws-change-me`、`secret`、`token` 这类占位 token；真实部署前请使用随机生成值或专门的密钥来源。

`--require-production-config` 会在启动时执行严格生产 gate。它会拒绝弱生产姿态，例如缺少控制 API token、缺少 OneBot token、缺少持久化 store、未启用任务编排、未启用 OneBot 反向 WebSocket、没有启用的 scanner、没有启用的已学习能力、非 loopback 控制绑定，或未启用高风险 owner 策略。

如果只是加载本地装饰器插件包：

```powershell
sb run --plugins my_bot_plugins --onebot-ws --enable-task-orchestrator
```

## 扫描与配置校验

不启动长运行服务，只做一次扫描并持久化学习结果：

```powershell
superbot-control --capabilities .superbot/capabilities.json --scanners .superbot/scanners.json --scan-once
```

扫描时如果某个 scanner 报错，命令会以 code `2` 退出，方便 CI 或部署脚本快速失败。`--scan-on-start` 会在服务绑定 HTTP 和 WebSocket 端口前刷新 scanner；如果扫描失败，默认拒绝启动。

不启动服务器，只校验配置：

```powershell
sb run --capabilities .superbot/capabilities.json --policies .superbot/policies.json --scanners .superbot/scanners.json --llm-provider .superbot/llm-provider.json --validate-config
```

如果同时传入 `--require-production-config`，会预览和生产启动相同的生产姿态 gate：

```powershell
sb run --capabilities .superbot/capabilities.json --policies .superbot/policies.json --scanners .superbot/scanners.json --llm-provider .superbot/llm-provider.json --api-token $env:SUPERBOT_API_TOKEN --onebot-ws --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --enable-task-orchestrator --validate-config --require-production-config
```

服务运行后，可以通过带 token 的 `GET /api/diagnostics` 查看同一套诊断结果；该接口支持 `strict=true` 和 `production=true` 查询参数，并会对 URL 凭据、query、fragment 和 secret-like 字段脱敏。

## Smoke 与生产验收

服务启动后，用 `superbot-smoke` 生成机器可读的验收证据：

```powershell
superbot-smoke --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --require-control-api-token --require-loopback-control-host --require-task-orchestrator --require-high-risk-owner-policy --require-persistent-stores --require-writable-stores --require-capabilities --require-enabled-capability --require-scanners --require-enabled-scanner --require-clean-scan --require-onebot-connection --expect-delivery-mode superbot_send --expect-owner 10000 --expect-self-id 10000 --expect-scanner yunzai --expect-enabled-scanner yunzai --expect-framework yunzai --expect-enabled-framework yunzai --expect-trace scanner:scan_all_completed
```

它可以检查控制 API 健康、token、loopback 绑定、任务编排、策略、持久化 store、capability、scanner、clean live scan、OneBot 连接和 trace。任何 required check 失败时，命令会输出 JSON 并以 code `2` 退出。

也可以让 smoke 工具做一次临时 OneBot WebSocket 握手：

```powershell
superbot-smoke --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --onebot-ws-url ws://127.0.0.1:4612/onebot/v11/ws --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --onebot-self-id "superbot-smoke" --require-onebot-smoke-connection --require-onebot-connection --expect-self-id superbot-smoke --expect-trace onebot:connection_registered
```

使用 `superbot-acceptance` 可以准备持久化 store、预览生产 gate，并打印 startup、smoke、OneBot smoke、外部证据以及 `capture_before` / `capture_after` 命令：

```powershell
superbot-acceptance commands --api-token $env:SUPERBOT_API_TOKEN --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --scanner yunzai --self-id 10000 --framework-root yunzai=C:\bots\Yunzai --expect-capability-id yunzai.paint --trigger-message "superbot draw kitten" --qq-group-id 30000 --napcat-action-log C:\captures\napcat-send-group-msg.json --print-json
```

推荐验收流程分三步：

```powershell
superbot-acceptance prepare --config-dir .superbot --owner 10000 --scanner-root yunzai=C:\bots\Yunzai --print-json
superbot-acceptance preflight --config-dir .superbot --api-token $env:SUPERBOT_API_TOKEN --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --owner 10000 --scanner-root yunzai=C:\bots\Yunzai --with-scan --print-json
superbot-acceptance commands --config-dir .superbot --api-token $env:SUPERBOT_API_TOKEN --onebot-token $env:SUPERBOT_ONEBOT_TOKEN --scanner yunzai --self-id 10000 --framework-root yunzai=C:\bots\Yunzai --expect-capability-id yunzai.paint --trigger-message "superbot draw kitten" --qq-group-id 30000 --napcat-action-log C:\captures\napcat-send-group-msg.json --with-scan --print-json
```

当已经配置好 scanner root 时，重点使用 `superbot-acceptance preflight --with-scan`，让预检先刷新一次真实扫描结果，再执行和 `sb run --require-production-config` 相同的生产 gate。

`prepare` 创建/合并本地 store，`preflight` 通过 `python -m superbot.cli run ... --validate-config --require-production-config` 校验和 `sb run` 相同的生产 gate。传入 `--with-scan` 时，preflight 会先运行一次 scan-once，把机器可读结果保存到 `.superbot/acceptance/scan.json`，并在 scanner 报错时直接失败。`commands` 打印最终启动、smoke、OneBot smoke、external evidence 以及前置/后置 capture 命令。

`commands` 还会输出 `artifact_commands`。这些命令已经带好 PowerShell 重定向，可以直接把 smoke、OneBot smoke、external evidence、capture result 和 verify JSON 保存到 `.superbot/acceptance/`，减少验收窗口里漏存产物的风险。生成的生产启动和 preflight 命令默认会带上 `--llm-provider CONFIG_DIR/llm-provider.json`，所以 Web 控制台保存的 AI 供应商配置会在验收重启时继续加载。
同一个 payload 还会输出 `readiness_gaps`：这是不会回显密钥的验收参数缺口清单，会提前提示是否缺真实 OneBot `self_id`、仓库外部框架 root、触发消息、QQ 群/用户目标或 NapCat raw action log。真实 QQ 触发窗口开始前先看这里，可以把不完整参数提前拦下，而不是等 capture 或最终 verify 才失败。
同一个 payload 还会输出 `acceptance_steps`，作为验收窗口的有序 runbook：preflight、启动服务、连接 NapCat/OneBot、smoke、external evidence、触发前 capture、可选 NapCat log baseline 复制、真实 QQ 触发、触发后 capture、最终 verify。
生成的后置 `capture_after` 命令会携带 `--wait-for-capture-ok --wait-deadline 30 --wait-interval 2`，最多等待 30 秒让控制台快照和 capture 检查通过；如果等待期间有失败尝试，会写入 `wait-attempts.json` 方便排查真实环境里的延迟。
如果传入了 `--napcat-action-log`，生成的 `artifact_commands` 还会包含 `napcat_action_log_baseline`，用于在 QQ 触发前复制一份 raw log baseline；后置 capture 会自动带上 `--baseline-napcat-action-log`，要求 NapCat send action 必须是 baseline 之后新增的记录。

验收窗口结束后，用 `verify` 汇总校验保存下来的 JSON 产物：

```powershell
superbot-acceptance verify --config-dir .superbot --require-capture-summary
```

它会检查 `preflight.json`、`smoke.json`、`onebot-smoke.json`、
`external-evidence.json`、生成的 `scan.json`、`capture-before-result.json`、`capture-after-result.json` 和后置 `capture-summary.json`，要求每个必要产物都存在、可解析，并且验收状态通过。默认生成的 capture summary 路径是 `.superbot/acceptance/after/capture-summary.json`。
最终 verify gate 还会交叉检查 NapCat 发送证据：raw log 是生产验收硬要求，必须通过存在、可读和发送动作检查；截图只作为辅助人工复核，声明后也必须通过存在、普通文件和非空检查。
如果 capture summary 声明了 raw log baseline，还必须通过 `new_napcat_*` 检查，避免旧日志记录被误当作本次触发证据。
capture summary 还必须同时声明触发消息和至少一个真实 QQ 目标（`qq_group_id` 或 `qq_user_id`）；只有触发文本、没有群号或私聊用户号的产物会被最终生产 verify 拒绝。
最终生产 verify 还要求写入 `capture-summary.json` 的 `superbot-evidence` `gate_result` 存在、通过，并且内部 summary/checks 不能有失败项。单独的 `capture-summary.json` 还必须和 `capture-after-result.json` 内嵌的 summary 一致，避免误用过期或换错的 capture 文件。使用等待模式时，后置 summary 还会记录 `wait.satisfied`；`wait-attempts.json` 会保留成功前或超时前的失败尝试。

其中生成的启动命令会统一使用：

- `sb run ... --validate-config`
- `sb run ... --scan-on-start`

## 外部证据捕获

最终验收不能只依赖本地测试。真实生产完成需要证明：

- `/api/connections` 中出现真实 NapCat 或兼容 OneBot 的 QQ `self_id`。
- scanner 指向工作区外的真实框架根目录。
- live scan-all 能发现非零插件和能力。
- 真实 QQ 消息触发后出现新的 dispatch、bridge 和 send/delivery trace。
- bridge trace 中有已经渲染完成的命令、选中的 capability；trigger/bridge/delivery 证据共享同一个 `dispatch_id`；delivery trace 的目标匹配本次 QQ 群或私聊用户。需要锁定某个能力时，可以传 `--expect-capability-id <id>`。
- NapCat action log 必须证明 `send_group_msg` 或 `send_private_msg` 成功发出；可解析的 JSON/JSONL action 记录还会校验 `status/retcode` 成功，并在提供 `qq_group_id/qq_user_id` 时要求同一条成功发送记录匹配本次触发目标。截图只能作为辅助人工复核，传 `--napcat-action-screenshot <path>` 后，非空截图文件也会写入 `capture-summary.json`。
  如果能在 QQ 触发前复制 raw log baseline，后置捕获应传入 `--baseline-napcat-action-log`，让 gate 要求新增的 `send_group_msg`/`send_private_msg` 记录通过 `new_napcat_*` 检查。

前置捕获：

```powershell
superbot-capture-evidence --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --expect-onebot-self-id 10000 --expect-framework-root yunzai=C:\bots\Yunzai --output-dir evidence\before
```

没有声明真实 `self_id`、framework root、trigger 元数据或 NapCat action log/screenshot
的 capture 只算快照，不会通过外部证据 gate。前置 capture 也应该至少声明真实
`--expect-onebot-self-id` 和 `--expect-framework-root`。

触发 QQ 消息前，如果使用 raw NapCat action log，先复制一份 baseline：

```powershell
New-Item -ItemType Directory -Force evidence\before | Out-Null
Copy-Item -LiteralPath C:\captures\napcat-send-group-msg.json -Destination evidence\before\napcat-action-log.baseline.json -Force
```

触发 QQ 消息后，再做后置捕获。把前置捕获的 `traces.json` 作为 `--baseline-traces` 传入，并把触发前复制的 raw log 作为 `--baseline-napcat-action-log` 传入，这样 gate 会要求本次触发新增了 dispatch、bridge、send/delivery trace 和 NapCat send action，而不是复用旧 trace 或旧日志：

```powershell
superbot-capture-evidence --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --expect-onebot-self-id 10000 --expect-framework-root yunzai=C:\bots\Yunzai --expect-capability-id yunzai.paint --trigger-message "superbot draw kitten" --qq-group-id 30000 --qq-user-id 20000 --baseline-traces evidence\before\traces.json --napcat-action-log C:\captures\napcat-send-group-msg.json --baseline-napcat-action-log evidence\before\napcat-action-log.baseline.json --napcat-action-screenshot C:\captures\napcat-send-group-msg.png --output-dir evidence\after --run-gate
```

外部证据 gate：

```powershell
superbot-evidence --control-url http://127.0.0.1:8612 --api-token $env:SUPERBOT_API_TOKEN --expect-onebot-self-id 10000 --expect-framework-root yunzai=C:\bots\Yunzai
```

`superbot-evidence` 会拒绝 `superbot-smoke` 这类保留 smoke 身份；默认也会拒绝工作区内的 fixture 路径，避免把实验数据误当作生产证据。它内部仍会使用 raw trace 做闭环判断，但输出到 `external-evidence.json` 的 `evidence.traces` 只保留脱敏后的审计摘要，例如 stage、message、dispatch、self_id、capability、framework、action、是否渲染过命令和目标元数据；原始 payload、prompt、命令正文、token 和密钥类字段不会进入这份留档。

### 当前真实外部证据边界

本仓库可以验证本地工具链、启动 gate、smoke 检查和验收产物校验器，但不包含真实外部环境证据本身。只有操作员从真实 NapCat 或兼容 OneBot 连接、工作区外的真实框架 checkout、以及真实 QQ 触发中捕获到产物后，部署验收才算完成。完成边界是：

- `superbot-acceptance verify --config-dir .superbot --require-capture-summary` 报告 `ok: true`。
- `superbot-evidence` 针对真实 `self_id` 和框架根目录报告 `ok: true`。
- 后置 `capture-summary.json` 报告 `capture_ok: true`，且 `capture_failures` 为空。
- 后置 `capture-summary.json` 证明 bridge 命令已经渲染、记录了选中的 capability，并且 delivery target 匹配本次触发的 QQ 群或私聊用户。
- NapCat action log 能证明本次触发目标对应的 `send_group_msg`/`send_private_msg` 结果；最终生产 verify 不再接受“仅截图”证据。如果提供了触发前 raw log baseline，证据必须来自 baseline 之后新增的发送记录。

更多细节见：

- [Deployment Checklist](docs/deployment-checklist.md)
- [External Evidence Capture](docs/external-evidence-capture.md)

## 自动化继续推进

Codex 自动化和并行子智能体应该按一个可重复的 readiness loop 继续推进：检查当前最高优先级缺口，完成一个边界清晰的小改动，运行对应单元测试或 smoke 检查，清理生成产物，然后进入下一个缺口，直到拿到真实外部验收证据。

每一轮继续任务都应该把这些本地检查作为基线：

```powershell
superbot-readiness
```

readiness 命令会运行完整单元测试、`compileall`、wheel build smoke、editable-install 和 wheel-install console 入口检查、`sb run --validate-config`、针对 `/health` 与带 token 的 `/api/status` 的 live `sb run` 启动 smoke，以及 lab acceptance harness。如果当前环境已经安装 `websockets`，它还会运行真实 WebSocket 聚焦测试；传入 `--with-onebot-ws-extra` 时会创建临时 venv、安装 `.[onebot-ws]` 并强制运行这些检查。

本地实验验收链路可以直接运行：

```powershell
superbot-lab-acceptance --output-dir .superbot/lab-acceptance/latest --reset-output-dir
```

它会创建实验 Yunzai fixture、刷新 scanner、启动真实 control API、接入内存 fake OneBot client、触发一条 fake QQ 群消息、采集前后证据并运行 acceptance verify。产物会标记 `lab_only: true`，不能替代生产 NapCat/QQ 证据。

后续自动化优先级是：

- 保持 readiness 覆盖范围与新增生产 gate 或命令同步。
- 任何启动、验收或证据命令变化时，同步更新 `README.md` 和 `README.zh-CN.md`。

最终完成仍然必须满足上面的真实外部证据边界：真实 NapCat 或兼容 OneBot 的
`self_id`、工作区外的真实框架 checkout、真实 QQ 触发、触发后的 dispatch 和 delivery capture、NapCat send-action 证据，以及
`superbot-acceptance verify --require-capture-summary` 针对这些保存产物报告通过。

## 控制服务

控制服务默认监听 `127.0.0.1:8612`，提供 Web 控制台和 JSON API。Web 控制台可在 `/` 打开，用于查看运行状态、生产完成度、当前最该处理的阻塞项、下一步行动中心、已学习能力、OneBot 连接快照、运行诊断、轨迹/日志、策略和扫描器配置；也提供“生产启动向导”和“AI 供应商”面板，用来生成不会回显密钥的生产校验、重启和 preflight 命令，配置 OpenAI 兼容模型并测试连通性；也可以确认 NapCat 是否连接到默认反向 WebSocket URL `ws://<ip>:4612/onebot/v11/ws`，查看最近分发活动，检查生产姿态，运行受控 OneBot 状态/登录/测试消息动作，调整策略，并运行单个 scanner 或 scan-all。控制台里的 JSON 技术预览默认收在“技术详情（默认折叠）”里，LLM 测试返回、OneBot 动作返回、扫描原始结果、验收预览和产物摘要都会先收起，日常先看中文摘要，排障时再展开；首页刷新按区块独立加载，如果某个 API 失败，只会在对应区块显示中文错误，其它区块会继续渲染；清空 AI 供应商或清除已保存密钥前需要二次确认，OneBot 发送测试消息前也会先校验 `self_id`、目标、消息内容和“我确认要发送”；生产启动向导和下一步行动中心里的命令块带一键复制按钮，复制的仍是环境变量占位命令，不会带出真实 token 或 AI 密钥。常用端点包括：

- `GET /health`
- `GET /api/status`
- `GET /api/diagnostics`
- `GET /api/startup/onboarding`
- `GET /api/acceptance/status`
- `GET /api/actions/status`
- `GET /api/artifacts/status`
- `GET /api/capabilities`
- `GET /api/capabilities/onboarding`
- `POST /api/capabilities/{capability_id}`
- `GET /api/scanners`
- `GET /api/scanners/onboarding`
- `POST /api/scanners`
- `POST /api/scanners/{framework}/scan`
- `POST /api/scanners/scan-all`
- `GET /api/policies`
- `GET /api/policies/onboarding`
- `POST /api/policies`
- `GET /api/llm/provider`
- `POST /api/llm/provider`
- `POST /api/llm/provider/test`
- `GET /api/onebot/onboarding`
- `GET /api/connections`
- `POST /api/onebot/action`
- `GET /api/traces`

`GET /api/diagnostics` 与 `sb run --validate-config` 使用同一套诊断引擎，支持 `strict=true` 和 `production=true` 查询参数，并会对 URL 凭据、query、fragment 与 secret-like 字段脱敏。`GET /api/startup/onboarding` 是控制台“生产启动向导”的只读接口：它返回脱敏后的 token 状态、持久化 store 状态、下一步阻塞项，以及可直接复制的配置校验、生产重启和 preflight 命令；这些命令会带上 `--llm-provider .superbot/llm-provider.json`，并只使用 `$env:SUPERBOT_API_TOKEN` 与 `$env:SUPERBOT_ONEBOT_TOKEN` 占位，不会回显真实控制台 token、OneBot token 或 AI 供应商 key。`GET /api/acceptance/status` 是只读验收总览：它汇总生产诊断、真实 OneBot/框架/能力/LLM 缺口、当前 `.superbot/acceptance` 产物校验结果、带环境变量占位的验收 runbook，以及和 `superbot-acceptance commands` 一致的脱敏 `readiness_gaps`；页面会据此提前提示缺不缺真实 self_id、外部框架 root、触发消息、QQ 目标或 NapCat raw log 参数。生产验收卡片里也有一个只影响本页会话的参数表单，可以填写真实触发消息、QQ群/私聊目标、期望能力 ID、NapCat raw action log 和可选截图路径；应用后会刷新缺口和 runbook，但不会写入持久化配置。生产验收卡片还会把 `artifact_commands` 渲染成可复制的“验收命令包”，优先展示会把 smoke、证据采集、capture 和 verify 输出保存到 `.superbot/acceptance/` 的命令，不需要再展开技术 JSON 手工寻找；命令包第一块支持“复制整包”，会按顺序带中文注释复制整套验收窗口命令，下面仍然保留逐条复制。它不会在页面加载时触发 scan-all，也不会回显当前 token。`GET /api/actions/status` 是控制台“下一步行动中心”的只读接口：它把验收阻塞项、生产启动、NapCat 接入、框架扫描、能力启用、安全策略、AI 供应商和产物中心聚合成优先级任务队列，并返回对应页面锚点、`readiness_gaps` 和 token-safe 命令；如果网页验收参数表单已填写，行动中心会用同一组参数刷新缺口和命令。响应只包含脱敏上下文和环境变量占位，不会回显真实控制台 token、OneBot token 或 AI 供应商 key。`GET /api/artifacts/status` 是控制台“产物中心”的只读接口：它只汇总 `.superbot/acceptance` 与 `.superbot/readiness` 的文件状态、最近 readiness 摘要和有限 JSON 摘要，不展开原始日志、命令行或密钥类字段。`GET /api/onebot/onboarding` 是控制台“NapCat 接入向导”的只读接口：它返回推荐反向 WS 地址、NapCat 填写项、token 状态、真实/测试连接数量、smoke 命令和下一步清单，并且不会回显真实 token。`GET /api/scanners/onboarding` 是控制台“框架扫描向导”的只读接口：它检查 scanner 配置、真实仓库外 root、能力学习状态和下一步动作，但不会自动运行 scan-all。`GET /api/capabilities/onboarding` 是控制台“能力启用向导”的只读接口：它汇总已学习/已启用/不可用能力、风险等级、需要主人权限的能力数量、来源框架、能力文件持久化状态，以及建议优先检查的能力。`GET /api/policies/onboarding` 是控制台“安全策略向导”的只读接口：它解释主人 QQ、高风险主人确认、策略文件持久化、用户/群白名单和黑名单数量是否满足生产建议；它可以从脱敏 trace 中提示最近候选用户/群号，但不会修改策略，也不会回显 token。`GET /api/traces` 默认返回脱敏后的 trace，Web 控制台也使用脱敏视图；`redacted=false` 必须配置并通过控制 API token，验收工具只在需要闭环证据校验所需的原始审计 payload 时才会这样请求。`POST /api/onebot/action` 是受控测试面，不是任意 OneBot 代理；它必须配置控制 API token，只允许 `get_status`、`get_login_info`、`send_private_msg`、`send_group_msg`，且发送动作必须显式传入 `confirm_send=true`。状态变更类 API 会受控制 API token 保护。能力、策略和 scanner 更新会写回对应 JSON store，并记录 control trace。

## 项目布局

- `superbot.core`: 应用容器、bot 运行时、事件、消息和控制流异常。
- `superbot.plugins`: 装饰器插件管理和 handler 分发。
- `superbot.adapters`: 协议适配器接口和实现。
- `superbot.adapters.onebot`: OneBot 协议实现。
- `superbot.bridges`: 能力调用到外部框架命令/API 的桥接。
- `superbot.scanners`: 外部框架源码扫描器。
- `superbot.control`: 控制服务、CLI、smoke、evidence 和 acceptance 工具。
- `superbot.utils`: 内部共享工具。

公共导入优先使用：

```python
from superbot import ...
```

内部框架代码可以从具体子包导入，例如 `superbot.core.events` 或 `superbot.plugins.manager`。

## 开发

运行测试：

```powershell
python -m unittest discover -s tests
```

核心 CI gate：

```powershell
python -m unittest discover -s tests -v
python -m compileall -q superbot tests
python -m pip wheel . --wheel-dir "$env:TEMP\superbot-wheel-verify"
python -m superbot.cli --help
python -m superbot --help
python -m superbot.cli run --help
python -m superbot.cli run --api-token dev-api-token --validate-config
python -m superbot.cli run --api-token dev-api-token --llm-decision-url http://127.0.0.1:9999/decide --validate-config
python -m superbot.cli run --api-token dev-api-token --validate-config --strict-validate-config
python -m superbot.cli run --api-token dev-api-token --validate-config --require-production-config
python -m superbot.control --help
python -m superbot.control.production_acceptance --help
python -m superbot.control.external_evidence_capture --help
python -m superbot.control.evidence --help
python -m superbot.control.lab_acceptance --help
python -m superbot.control.readiness --help
python -m superbot.control.smoke --help
superbot-acceptance --help
superbot-lab-acceptance --help
superbot-readiness --help
sb --help
sb run --help
sb run --api-token dev-api-token --validate-config
sb run --api-token dev-api-token --validate-config --strict-validate-config
superbot-control --help
superbot-capture-evidence --help
superbot-evidence --help
superbot-smoke --help
```

在本仓库使用的 Codex desktop 运行时中，可靠 Python 路径是：

```powershell
C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe -m unittest discover -s tests -v
```

安装 `super-bot[onebot-ws]` 或 `websockets>=12` 后，可以启用真实 WebSocket server/client 集成测试；否则相关测试会跳过，fake transport 覆盖仍会运行。

聚焦 WebSocket 检查：

```powershell
python -m unittest tests.test_core.CoreTests.test_onebot_reverse_ws_real_websockets_server_roundtrip_when_available tests.test_core.CoreTests.test_control_smoke_onebot_ws_handshake_when_available tests.test_core.CoreTests.test_control_smoke_onebot_ws_connection_visible_when_available tests.test_core.CoreTests.test_control_smoke_onebot_ws_trace_expectation_when_available -v
```
