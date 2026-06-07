from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
ASSETS_DIR = DOCS_DIR / "assets"
DOCX_PATH = DOCS_DIR / "super-bot-framework-summary-v0.2.docx"
DIAGRAM_PATH = ASSETS_DIR / "super-bot-architecture-v0.2.png"

COLORS = {
    "ink": "1F2937",
    "muted": "64748B",
    "blue": "2563EB",
    "blue_dark": "1E3A8A",
    "blue_soft": "DBEAFE",
    "green": "059669",
    "green_soft": "DCFCE7",
    "yellow": "B45309",
    "yellow_soft": "FEF3C7",
    "purple": "7C3AED",
    "purple_soft": "EDE9FE",
    "rose": "BE123C",
    "rose_soft": "FFE4E6",
    "gray_soft": "F8FAFC",
    "border": "CBD5E1",
}


def font_path() -> str:
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    raise FileNotFoundError("No usable font found")


def pil_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    if bold and Path(r"C:\Windows\Fonts\msyhbd.ttc").exists():
        return ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", size)
    return ImageFont.truetype(font_path(), size)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for char in text:
        trial = current + char
        if draw.textbbox((0, 0), trial, font=font)[2] <= width:
            current = trial
            continue
        if current:
            lines.append(current)
        current = char
    if current:
        lines.append(current)
    return lines


def rounded_box(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    fill: str,
    outline: str = COLORS["border"],
    radius: int = 18,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(xy, radius=radius, fill="#" + fill, outline="#" + outline, width=width)


def draw_centered_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    title: str,
    body: str,
    title_color: str,
) -> None:
    x1, y1, x2, y2 = xy
    title_font = pil_font(25, bold=True)
    body_font = pil_font(19)
    max_width = x2 - x1 - 34
    title_lines = wrap_text(draw, title, title_font, max_width)
    body_lines = wrap_text(draw, body, body_font, max_width)
    total_height = len(title_lines) * 32 + len(body_lines) * 25 + 8
    y = y1 + ((y2 - y1) - total_height) // 2
    for line in title_lines:
        bbox = draw.textbbox((0, 0), line, font=title_font)
        draw.text((x1 + (x2 - x1 - (bbox[2] - bbox[0])) / 2, y), line, fill="#" + title_color, font=title_font)
        y += 32
    y += 8
    for line in body_lines:
        bbox = draw.textbbox((0, 0), line, font=body_font)
        draw.text((x1 + (x2 - x1 - (bbox[2] - bbox[0])) / 2, y), line, fill="#" + COLORS["ink"], font=body_font)
        y += 25


def draw_arrow(draw: ImageDraw.ImageDraw, start: tuple[int, int], end: tuple[int, int], color: str = COLORS["muted"]) -> None:
    draw.line([start, end], fill="#" + color, width=4)
    sx, sy = start
    ex, ey = end
    if abs(ex - sx) >= abs(ey - sy):
        if ex >= sx:
            points = [(ex, ey), (ex - 16, ey - 9), (ex - 16, ey + 9)]
        else:
            points = [(ex, ey), (ex + 16, ey - 9), (ex + 16, ey + 9)]
    else:
        if ey >= sy:
            points = [(ex, ey), (ex - 9, ey - 16), (ex + 9, ey - 16)]
        else:
            points = [(ex, ey), (ex - 9, ey + 16), (ex + 9, ey + 16)]
    draw.polygon(points, fill="#" + color)


def create_diagram() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (2000, 1380), "#FFFFFF")
    draw = ImageDraw.Draw(image)

    title_font = pil_font(44, bold=True)
    subtitle_font = pil_font(23)
    draw.text((70, 55), "super-bot v0.2 架构导览图", fill="#" + COLORS["blue_dark"], font=title_font)
    draw.text(
        (70, 112),
        "精准唤醒判断 + 外部框架插件自动发现/学习 + LLM 能力路由",
        fill="#" + COLORS["muted"],
        font=subtitle_font,
    )

    boxes = {
        "user": (70, 205, 390, 345, COLORS["gray_soft"], COLORS["blue"], "用户 / QQ 会话", "正常说话：菲比开头，或句中提到菲比"),
        "trigger": (500, 205, 850, 345, COLORS["blue_soft"], COLORS["blue"], "双模式触发门", "前缀直接分析；句中提及先判断是否真在请求"),
        "llm": (960, 205, 1310, 345, COLORS["purple_soft"], COLORS["purple"], "LLM 决策中心", "是否调用、调用什么、参数与置信度"),
        "router": (1420, 205, 1770, 345, COLORS["yellow_soft"], COLORS["yellow"], "任务编排器", "只有确认调用后，才发送启动/开始/结束状态语"),
        "index": (960, 425, 1310, 565, COLORS["green_soft"], COLORS["green"], "能力索引", "功能、指令、参数、示例、风险、权限、版本指纹"),
        "safe": (1420, 425, 1770, 565, COLORS["gray_soft"], COLORS["blue_dark"], "策略与安全", "权限、白名单、高风险指令审核、置信度阈值"),
        "yunzai": (90, 700, 410, 835, COLORS["rose_soft"], COLORS["rose"], "Yunzai Bridge", "image.draw -> #bnn {prompt}"),
        "astrbot": (520, 700, 840, 835, COLORS["blue_soft"], COLORS["blue"], "AstrBot Bridge", "后续接入插件生态"),
        "nonebot": (950, 700, 1270, 835, COLORS["purple_soft"], COLORS["purple"], "NoneBot Bridge", "后续接入插件生态"),
        "future": (1380, 700, 1700, 835, COLORS["green_soft"], COLORS["green"], "更多框架", "GSCore / 其他生态持续扩展"),
        "result": (1240, 930, 1900, 1065, COLORS["gray_soft"], COLORS["blue_dark"], "结果与收尾", "外部框架可直接发结果；super-bot 观察任务状态并提示：任务结束..."),
        "framework": (70, 1170, 400, 1305, COLORS["rose_soft"], COLORS["rose"], "外部框架插件区", "Yunzai 等框架新增、更新或删除插件"),
        "watcher": (520, 1170, 850, 1305, COLORS["blue_soft"], COLORS["blue"], "插件变化监听", "目录、配置、插件列表、包管理记录"),
        "learner": (960, 1170, 1310, 1305, COLORS["green_soft"], COLORS["green"], "插件学习流水线", "读取 README/帮助/菜单/源码线索，生成能力卡"),
    }

    for x1, y1, x2, y2, fill, color, title, body in boxes.values():
        rounded_box(draw, (x1, y1, x2, y2), fill)
        draw_centered_text(draw, (x1, y1, x2, y2), title, body, color)

    draw_arrow(draw, (390, 275), (500, 275))
    draw_arrow(draw, (850, 275), (960, 275))
    draw_arrow(draw, (1310, 275), (1420, 275))
    draw_arrow(draw, (1135, 425), (1135, 345))
    draw_arrow(draw, (1595, 345), (1595, 425))
    draw_arrow(draw, (1595, 565), (1595, 650))
    draw.line([(250, 650), (1540, 650)], fill="#" + COLORS["muted"], width=4)
    draw_arrow(draw, (250, 650), (250, 700))
    draw_arrow(draw, (680, 650), (680, 700))
    draw_arrow(draw, (1110, 650), (1110, 700))
    draw_arrow(draw, (1540, 650), (1540, 700))
    draw_arrow(draw, (1540, 835), (1540, 930))

    draw_arrow(draw, (400, 1238), (520, 1238))
    draw_arrow(draw, (850, 1238), (960, 1238))
    draw.line([(1135, 1170), (1135, 1080), (860, 1080), (860, 495)], fill="#" + COLORS["muted"], width=4)
    draw_arrow(draw, (860, 495), (960, 495))

    note_font = pil_font(21)
    rounded_box(draw, (70, 425, 760, 565), COLORS["gray_soft"])
    draw.text((95, 455), "不会因为聊到“菲比”两个字就启动", fill="#" + COLORS["blue_dark"], font=pil_font(25, bold=True))
    draw.text((95, 492), "只有检测到用户在请求菲比执行任务，且能力匹配与置信度达标，才发送状态语。", fill="#" + COLORS["ink"], font=note_font)

    rounded_box(draw, (1370, 1170, 1900, 1305), COLORS["yellow_soft"])
    draw.text((1395, 1200), "新插件随时跟上", fill="#" + COLORS["yellow"], font=pil_font(25, bold=True))
    draw.text((1395, 1238), "插件变化 -> AI 学习 -> 能力索引更新 -> 下次对话可路由。", fill="#" + COLORS["ink"], font=note_font)

    image.save(DIAGRAM_PATH)


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_cell_width(cell, width_dxa: int) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_w = tc_pr.first_child_found_in("w:tcW")
    if tc_w is None:
        tc_w = OxmlElement("w:tcW")
        tc_pr.append(tc_w)
    tc_w.set(qn("w:w"), str(width_dxa))
    tc_w.set(qn("w:type"), "dxa")


def set_table_width(table, width_dxa: int = 9360, indent_dxa: int = 120) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.first_child_found_in("w:tblW")
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(width_dxa))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_ind = OxmlElement("w:tblInd")
    tbl_ind.set(qn("w:w"), str(indent_dxa))
    tbl_ind.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_ind)


def set_run_font(run, size: float | None = None, bold: bool | None = None, color: str | None = None) -> None:
    run.font.name = "Microsoft YaHei"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = RGBColor.from_string(color)


def add_paragraph(doc: Document, text: str = "", style: str | None = None):
    paragraph = doc.add_paragraph(style=style)
    if text:
        run = paragraph.add_run(text)
        set_run_font(run)
    return paragraph


def add_heading(doc: Document, text: str, level: int) -> None:
    paragraph = doc.add_heading(level=level)
    run = paragraph.add_run(text)
    set_run_font(run, size={1: 16, 2: 13, 3: 12}.get(level, 12), bold=True, color="2E74B5" if level < 3 else "1F4D78")


def add_bullets(doc: Document, items: list[str]) -> None:
    for item in items:
        paragraph = doc.add_paragraph(style="List Bullet")
        run = paragraph.add_run(item)
        set_run_font(run)


def add_numbers(doc: Document, items: list[str]) -> None:
    for item in items:
        paragraph = doc.add_paragraph(style="List Number")
        run = paragraph.add_run(item)
        set_run_font(run)


def style_document(doc: Document) -> None:
    section = doc.sections[0]
    section.top_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)
    section.header_distance = Inches(0.492)
    section.footer_distance = Inches(0.492)

    normal = doc.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor.from_string(COLORS["ink"])
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.1

    for style_name, size, color, before, after in [
        ("Heading 1", 16, "2E74B5", 16, 8),
        ("Heading 2", 13, "2E74B5", 12, 6),
        ("Heading 3", 12, "1F4D78", 8, 4),
    ]:
        style = doc.styles[style_name]
        style.font.name = "Microsoft YaHei"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.font.bold = True
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)


def style_table_text(table) -> None:
    for row in table.rows:
        for cell in row.cells:
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    set_run_font(run)


def add_two_col_table(doc: Document, headers: tuple[str, str], rows: list[tuple[str, str]], header_fill: str = "F2F4F7") -> None:
    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    set_table_width(table)
    table.rows[0].cells[0].text = headers[0]
    table.rows[0].cells[1].text = headers[1]
    for cell in table.rows[0].cells:
        set_cell_shading(cell, header_fill)
    for key, value in rows:
        row = table.add_row().cells
        row[0].text = key
        row[1].text = value
        set_cell_width(row[0], 2300)
        set_cell_width(row[1], 7060)
    style_table_text(table)


def create_docx() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    create_diagram()

    doc = Document()
    style_document(doc)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    title_run = title.add_run("super-bot 框架构想总结 v0.2")
    set_run_font(title_run, size=24, bold=True, color=COLORS["blue_dark"])

    subtitle = doc.add_paragraph()
    subtitle_run = subtitle.add_run("新增：外部框架插件自动学习与精准双模式唤醒")
    set_run_font(subtitle_run, size=12, color=COLORS["muted"])

    meta = doc.add_paragraph()
    meta_run = meta.add_run("版本：概念归纳稿 v0.2    日期：2026-06-06")
    set_run_font(meta_run, size=10, color=COLORS["muted"])

    add_heading(doc, "1. v0.2 的核心增量", 1)
    add_paragraph(
        doc,
        "v0.2 在 v0.1 的“LLM 自然语言调度中枢”基础上，新增两个关键要求：第一，外部框架已经部署并安装了大量插件后，"
        "super-bot 要能持续发现新增或更新的插件，并调用 AI 自动学习插件的功能、指令、参数、触发条件和使用限制；第二，"
        "super-bot 不能因为消息里出现“菲比”两个字就启动任务，而是要把唤醒分成明确前缀和句中精准判断两类。"
    )

    add_heading(doc, "2. 自动发现与学习外部插件", 1)
    add_paragraph(
        doc,
        "当 Yunzai、AstrBot、NoneBot、GSCore 等框架新增插件时，super-bot 应该把它当成“能力变化事件”，进入学习流水线。"
        "学习结果不是一段随意总结，而是一张结构化能力卡，写入能力索引，后续 LLM 决策中心就可以用这张能力卡进行路由。"
    )
    add_numbers(
        doc,
        [
            "插件变化监听：监控目标框架插件目录、配置文件、插件列表命令、包管理记录或框架提供的插件 API。",
            "资料采集：读取 README、help、菜单、示例、配置项、命令声明、源码中的指令匹配逻辑和权限说明。",
            "AI 学习：调用 LLM 把采集材料整理成能力卡，包含功能说明、全部指令、自然语言触发语义、参数、示例和风险等级。",
            "能力索引更新：为插件生成版本指纹和能力 ID，写入本地能力库/向量索引；插件更新时重新学习，插件删除时禁用能力。",
            "安全校验：危险能力、管理能力、付费能力或高风险指令不能自动开放，需要进入人工确认或白名单策略。",
        ],
    )

    add_heading(doc, "3. 精准双模式唤醒", 1)
    add_paragraph(doc, "super-bot 对“菲比”的触发应分为两种模式，避免误触发。")
    add_two_col_table(
        doc,
        ("触发模式", "行为规则"),
        [
            (
                "前缀模式",
                "消息以“菲比”开头，例如“菲比帮我画一只猫”。这种情况进入 LLM 决策，但仍然不是必然调用工具；如果只是聊天，仍可普通回复。",
            ),
            (
                "句中精准模式",
                "消息中出现“菲比”，但不是前缀，例如“这张图让菲比画一下可以吗”。这时先做触发分类，只有判断用户确实在请求菲比执行任务，才进入工具调用流程。",
            ),
            (
                "非触发情况",
                "例如“我今天看到菲比这个名字”“菲比这个词挺可爱”。虽然包含关键词，但用户没有请求执行任务，不能发送“启动超级菲比...”这种状态语。",
            ),
        ],
        "E8EEF5",
    )

    add_heading(doc, "4. 什么时候才能发送状态语", 1)
    add_paragraph(
        doc,
        "“启动超级菲比...”“开始绘画...”“任务结束...”这些状态语只能在 LLM 确认要调用外部能力后发送。"
        "关键词命中不等于任务启动。建议运行时判断顺序如下："
    )
    add_numbers(
        doc,
        [
            "先判断消息是否进入候选范围：前缀为菲比，或句中出现菲比且可能是在点名请求。",
            "再让触发分类器判断用户是否真的要求菲比做事。",
            "再让 LLM 决策中心输出 should_call、intent、target_capability、arguments、confidence。",
            "只有 should_call=true 且 confidence 达标，才发送启动状态语并进入任务编排。",
            "如果只是聊天、没有工具意图、能力不匹配或权限不足，就不启动任务；必要时普通回复或追问。",
        ],
    )

    add_heading(doc, "5. 架构导览图 v0.2", 1)
    add_paragraph(doc, "新版图把“插件变化监听”和“插件学习流水线”加入主架构，并把触发入口改为双模式精准判断。")
    doc.add_picture(str(DIAGRAM_PATH), width=Inches(6.5))

    add_heading(doc, "6. 能力卡建议字段", 1)
    add_two_col_table(
        doc,
        ("字段", "说明"),
        [
            ("capability_id", "统一能力 ID，例如 image.draw、music.play、group.manage.ban。"),
            ("framework", "能力所在框架，例如 yunzai-bot、astrbot、nonebot、gscore。"),
            ("plugin_name", "插件名称、插件目录、插件版本、来源仓库。"),
            ("commands", "插件可触发的全部指令模板，例如 #bnn {prompt}、#帮助、/draw {prompt}。"),
            ("natural_language_triggers", "LLM 用来匹配自然语言的语义描述，例如画图、生成图片、帮我出图。"),
            ("arguments_schema", "参数字段、类型、是否必填、默认值和抽取规则。"),
            ("examples", "自然语言请求与实际框架指令的映射示例。"),
            ("permissions", "谁能用、哪些群能用、是否需要主人权限、是否需要人工确认。"),
            ("risk_level", "普通、敏感、高危；用于防止自动调用管理类或破坏性命令。"),
            ("result_mode", "外部框架直接发送，或结果回到 super-bot 统一发送。"),
            ("version_fingerprint", "插件文件、配置和说明的摘要，用于判断是否需要重新学习。"),
        ],
        "F2F4F7",
    )

    add_heading(doc, "7. 插件学习示例：Yunzai 绘图插件", 1)
    add_paragraph(doc, "假设 Yunzai 新增了一个绘图插件，学习后的能力卡可以长这样：")
    add_two_col_table(
        doc,
        ("字段", "示例"),
        [
            ("capability_id", "image.draw"),
            ("framework", "yunzai-bot"),
            ("plugin_name", "bnn-image-plugin"),
            ("commands", "#bnn {prompt}"),
            ("natural_language_triggers", "画图、出图、生成图片、帮我画、绘制某个东西。"),
            ("arguments_schema", "prompt：用户想画的内容；style：可选；target：当前群或好友。"),
            ("example_mapping", "“菲比帮我画一只小猫” -> “#bnn 一只小猫”。"),
            ("result_mode", "framework_direct_send：Yunzai 插件直接把结果发到原会话。"),
        ],
        "E8EEF5",
    )

    add_heading(doc, "8. LLM 决策输出建议", 1)
    add_paragraph(doc, "为了让运行时稳定，LLM 不应该直接输出一段自由文本，而应该输出结构化决策：")
    add_bullets(
        doc,
        [
            "triggered：是否进入候选触发范围。",
            "trigger_reason：前缀触发、句中点名请求、普通提及不触发。",
            "should_call：是否需要调用外部框架能力。",
            "intent：用户意图，例如 image.draw。",
            "target_capability：命中的能力卡 ID。",
            "arguments：从消息中抽取出的参数。",
            "confidence：触发和能力选择的置信度。",
            "need_clarification：是否需要追问用户补充参数。",
            "status_messages：真正启动任务后才发送的状态语。",
        ],
    )

    add_heading(doc, "9. 首期实现建议调整", 1)
    add_bullets(
        doc,
        [
            "先实现手动登记能力 + 文件变化监听，自动学习可以先支持 Yunzai 插件目录。",
            "先把能力卡存成 JSON 文件，后续再升级到数据库或向量索引。",
            "先实现“菲比前缀”和“句中菲比精准判断”两个触发器。",
            "先把高风险能力默认设为 disabled，需要配置白名单后才能调用。",
            "先支持外部框架直接发结果，super-bot 负责任务状态记录与收尾提示。",
        ],
    )

    add_heading(doc, "10. 仍需你确认的问题", 1)
    add_bullets(
        doc,
        [
            "插件自动学习是否允许读取外部框架插件源码，还是只读取 README/帮助/菜单？",
            "新增插件学完后是否自动启用，还是先进入待确认状态？",
            "句中出现“菲比”时，触发置信度阈值应该偏保守还是偏灵敏？",
            "Yunzai 等框架的插件结果是否都允许直接发送到原群/好友？",
            "是否需要为每个框架维护一个“插件能力扫描适配器”？",
        ],
    )

    footer = doc.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer_run = footer.add_run("super-bot concept summary v0.2")
    set_run_font(footer_run, size=9, color=COLORS["muted"])

    doc.save(DOCX_PATH)


if __name__ == "__main__":
    create_docx()
    print(DOCX_PATH)
    print(DIAGRAM_PATH)
