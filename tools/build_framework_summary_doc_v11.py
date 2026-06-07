from __future__ import annotations

import importlib.util
from pathlib import Path

from docx import Document
from docx.shared import Inches
from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
ASSETS_DIR = DOCS_DIR / "assets"
DOCX_PATH = DOCS_DIR / "super-bot-framework-summary-v1.1.docx"
CONNECTION_DIAGRAM_PATH = ASSETS_DIR / "super-bot-qq-connection-v1.1.png"

BASE_SCRIPT = ROOT / "tools" / "build_framework_summary_doc_v1.py"
spec = importlib.util.spec_from_file_location("build_framework_summary_doc_v1", BASE_SCRIPT)
if spec is None or spec.loader is None:
    raise RuntimeError(f"cannot import base document builder: {BASE_SCRIPT}")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


def create_connection_diagram() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (2200, 1260), "#FFFFFF")
    draw = ImageDraw.Draw(image)

    draw.text((70, 55), "super-bot v1.1 QQ 接入拓扑", fill="#" + base.COLORS["blue_dark"], font=base.pil_font(44, bold=True))
    draw.text((70, 112), "NapCat / BotShepherd / OneBot v11 Reverse WebSocket / 多账号同入口", fill="#" + base.COLORS["muted"], font=base.pil_font(23))

    boxes = {
        "napcat_a": (70, 215, 400, 350, base.COLORS["rose_soft"], base.COLORS["rose"], "NapCat 实例 A", "QQ 账号 A，OneBot v11 反向 WS 客户端"),
        "napcat_b": (70, 410, 400, 545, base.COLORS["rose_soft"], base.COLORS["rose"], "NapCat 实例 B", "QQ 账号 B，连接同一个 super-bot 地址"),
        "napcat_c": (70, 605, 400, 740, base.COLORS["rose_soft"], base.COLORS["rose"], "NapCat 实例 C", "QQ 账号 C，可继续横向扩展"),
        "shepherd": (540, 350, 930, 560, base.COLORS["blue_soft"], base.COLORS["blue"], "BotShepherd", "可选代理/管理层：统一转发、黑名单、统计和别名防冲突"),
        "endpoint": (1080, 350, 1540, 560, base.COLORS["green_soft"], base.COLORS["green"], "super-bot WS 入口", "统一 URL：/onebot/v11/ws；多账号同入口"),
        "registry": (1690, 215, 2070, 350, base.COLORS["yellow_soft"], base.COLORS["yellow"], "连接注册表", "按 self_id 维护连接：self_id -> WS"),
        "api": (1690, 410, 2070, 545, base.COLORS["purple_soft"], base.COLORS["purple"], "API 调用路由", "bot.send 根据 self_id 找 WS；echo 匹配 API 响应"),
        "events": (1690, 605, 2070, 740, base.COLORS["gray_soft"], base.COLORS["blue_dark"], "事件分发", "消息事件携带 self_id，进入 LLM 调度与插件调用"),
        "note": (540, 800, 1540, 930, base.COLORS["gray_soft"], base.COLORS["blue_dark"], "兼容性原则", "像 NoneBot 一样：一个上报入口服务多个账号；不要把一个 WS 地址绑定死一个 NapCat"),
        "paths": (540, 985, 2070, 1130, base.COLORS["yellow_soft"], base.COLORS["yellow"], "兼容路径建议", "/onebot/v11/   /onebot/v11/ws   /onebot/v11/ws/   /ws；优先读取 X-Self-ID，事件 self_id 作为兜底"),
    }

    for x1, y1, x2, y2, fill, color, title, body in boxes.values():
        base.rounded_box(draw, (x1, y1, x2, y2), fill)
        base.draw_centered_text(draw, (x1, y1, x2, y2), title, body, color)

    base.draw_arrow(draw, (400, 282), (540, 405))
    base.draw_arrow(draw, (400, 477), (540, 455))
    base.draw_arrow(draw, (400, 672), (540, 505))
    base.draw_arrow(draw, (930, 455), (1080, 455))
    base.draw_arrow(draw, (1540, 455), (1690, 282))
    base.draw_arrow(draw, (1540, 455), (1690, 477))
    base.draw_arrow(draw, (1540, 455), (1690, 672))
    base.draw_arrow(draw, (1270, 560), (1270, 800))

    direct_font = base.pil_font(21)
    draw.text((540, 250), "也允许 NapCat 直接连接 super-bot，BotShepherd 是推荐的管理代理层，不是强绑定依赖。", fill="#" + base.COLORS["muted"], font=direct_font)
    draw.line([(405, 250), (1075, 350)], fill="#" + base.COLORS["border"], width=3)

    image.save(CONNECTION_DIAGRAM_PATH)


def restyle_last_table(doc: Document) -> None:
    table = doc.tables[-1]
    base.set_table_width(table)
    for row in table.rows:
        for cell in row.cells:
            cell.vertical_alignment = base.WD_ALIGN_VERTICAL.CENTER
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    base.set_run_font(run)


def append_v11_sections(doc: Document) -> None:
    base.add_heading(doc, "15. QQ / NapCat 接入方案 v1.1", 1)
    base.add_paragraph(
        doc,
        "super-bot 与 QQ 的主接入方案采用 OneBot v11 反向 WebSocket。NapCat 作为 OneBot 协议实现端，主动连接 super-bot 或 BotShepherd；"
        "super-bot 作为 WebSocket Server 接收事件并通过同一连接发起 API 调用。"
    )
    base.add_paragraph(
        doc,
        "关键设计是：一个统一 WebSocket 入口可以服务多个 NapCat 实例。每个 NapCat/QQ 账号仍然拥有自己的连接，但它们都连接到同一个 URL，"
        "super-bot 内部通过 self_id 区分账号，而不是为每个 NapCat 单独配置一个 WS 地址。"
    )

    base.add_heading(doc, "15.1 推荐连接拓扑", 2)
    doc.add_picture(str(CONNECTION_DIAGRAM_PATH), width=Inches(6.5))

    base.add_heading(doc, "15.2 连接模式", 2)
    base.add_two_col_table(
        doc,
        ("模式", "说明"),
        [
            ("直接连接", "多个 NapCat 实例直接连接 super-bot 的统一 WS 地址，例如 ws://127.0.0.1:4612/onebot/v11/ws。"),
            ("BotShepherd 代理", "NapCat 先接入 BotShepherd，再由 BotShepherd 转发到 super-bot。适合统一管理多账号、统计、黑名单、别名冲突和跨框架接入。"),
            ("兼容目标", "super-bot 要能作为 BotShepherd 的下游框架，也要允许 NapCat 直接连接，避免部署形态被锁死。"),
        ],
        "E8EEF5",
    )

    base.add_heading(doc, "15.3 NoneBot 风格多 Bot 连接模型", 2)
    base.add_bullets(
        doc,
        [
            "super-bot 暴露一个统一 OneBot v11 Reverse WebSocket Server，而不是每个账号一个独立配置项。",
            "兼容路径建议包含 /onebot/v11/、/onebot/v11/ws、/onebot/v11/ws/、/ws。",
            "连接建立时优先读取 X-Self-ID；事件 payload 中的 self_id 作为兜底校验。",
            "连接注册表使用 self_id -> connection 管理多个账号。",
            "同一个 self_id 重连时采用新连接接管旧连接，避免旧连接残留导致重复收发。",
            "API 请求使用 echo 关联响应；echo 等待池按连接或 self_id 隔离，不能全局混用。",
            "消息事件进入统一 LLM 调度流程，但 bot.send 必须根据事件 self_id 回到正确账号连接。",
        ],
    )

    base.add_heading(doc, "15.4 需要避免的错误设计", 2)
    base.add_bullets(
        doc,
        [
            "不要让 adapter 只保存一个 websocket，否则天然不支持多 NapCat。",
            "不要把一个 WS URL 绑定死一个 QQ 账号。",
            "不要要求用户在 super-bot 控制端为每个 NapCat 手动新建独立 Bot 配置。",
            "不要把 self_id 只写进静态配置，应优先从连接头和事件中识别。",
            "不要把 echo 响应等待池做成全局单池，避免多账号 API 响应串线。",
        ],
    )

    base.add_heading(doc, "15.5 建议源码模块", 2)
    base.add_two_col_table(
        doc,
        ("模块", "职责"),
        [
            ("adapters/onebot/v11/transport/reverse_ws.py", "OneBot v11 反向 WebSocket 服务端，监听统一接入路径。"),
            ("adapters/onebot/v11/transport/connection.py", "管理单个 NapCat/BotShepherd WebSocket 连接、收发、关闭、重连接管。"),
            ("adapters/onebot/v11/transport/registry.py", "维护 self_id -> connection 映射和多账号在线状态。"),
            ("adapters/onebot/v11/transport/api.py", "封装 action/params/echo 请求，按连接等待响应。"),
            ("adapters/onebot/v11/events.py", "把 OneBot 事件规范化为 super-bot Event，并保留 self_id、group_id、user_id。"),
            ("control/pages/connections", "8612 控制端连接页，展示在线 NapCat、self_id、来源、延迟、重连次数。"),
        ],
        "F2F4F7",
    )

    base.add_heading(doc, "15.6 资料来源", 2)
    base.add_two_col_table(
        doc,
        ("资料", "地址"),
        [
            ("NapCatQQ", "https://napneko.github.io/"),
            ("NapCat OneBot 网络基础", "https://www.napcat.wiki/onebot/network"),
            ("BotShepherd", "https://github.com/Loping151/BotShepherd"),
            ("NoneBot OneBot v11 连接配置", "https://onebot.adapters.nonebot.dev/docs/guide/setup/"),
            ("OneBot v11 反向 WebSocket 标准", "https://283375.github.io/onebot_v11_vitepress/communication/ws-reverse.html"),
        ],
        "E8EEF5",
    )

    base.add_heading(doc, "16. v1.1 结论", 1)
    base.add_paragraph(
        doc,
        "v1.1 在 v1 总体方案上补齐 QQ 接入层。super-bot 应按 NoneBot 风格实现 OneBot v11 反向 WebSocket 服务端，"
        "支持一个统一 WS 地址接入多个 NapCat 实例，并兼容 BotShepherd 作为代理和管理层。这个设计会直接影响后续 adapter 的数据结构，"
        "因此从第一版实现开始就必须按 self_id 多连接模型设计。"
    )


def update_title(doc: Document) -> None:
    if doc.paragraphs and doc.paragraphs[0].runs:
        doc.paragraphs[0].runs[0].text = "super-bot 框架构想最终总纲 v1.1"
    if len(doc.paragraphs) > 1 and doc.paragraphs[1].runs:
        doc.paragraphs[1].runs[0].text = "融合 v0.1-v0.3，并补充 QQ / NapCat / BotShepherd / OneBot v11 WS 接入方案"


def create_docx() -> None:
    base.create_docx()
    create_connection_diagram()
    doc = Document(base.DOCX_PATH)
    update_title(doc)
    append_v11_sections(doc)
    footer = doc.sections[0].footer.paragraphs[0]
    if footer.runs:
        footer.runs[0].text = "super-bot framework summary v1.1"
    doc.save(DOCX_PATH)


if __name__ == "__main__":
    create_docx()
    print(DOCX_PATH)
    print(CONNECTION_DIAGRAM_PATH)
