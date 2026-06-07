from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
ASSETS_DIR = DOCS_DIR / "assets"
DOCX_PATH = DOCS_DIR / "super-bot-framework-summary.docx"
DIAGRAM_PATH = ASSETS_DIR / "super-bot-architecture.png"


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
    title_font = pil_font(27, bold=True)
    body_font = pil_font(21)
    max_width = x2 - x1 - 34
    title_lines = wrap_text(draw, title, title_font, max_width)
    body_lines = wrap_text(draw, body, body_font, max_width)
    title_height = len(title_lines) * 34
    body_height = len(body_lines) * 28
    y = y1 + ((y2 - y1) - title_height - body_height - 8) // 2
    for line in title_lines:
        bbox = draw.textbbox((0, 0), line, font=title_font)
        draw.text((x1 + (x2 - x1 - (bbox[2] - bbox[0])) / 2, y), line, fill="#" + title_color, font=title_font)
        y += 34
    y += 8
    for line in body_lines:
        bbox = draw.textbbox((0, 0), line, font=body_font)
        draw.text((x1 + (x2 - x1 - (bbox[2] - bbox[0])) / 2, y), line, fill="#" + COLORS["ink"], font=body_font)
        y += 28


def draw_arrow(draw: ImageDraw.ImageDraw, start: tuple[int, int], end: tuple[int, int], color: str = COLORS["muted"]) -> None:
    draw.line([start, end], fill="#" + color, width=4)
    sx, sy = start
    ex, ey = end
    if ex >= sx:
        points = [(ex, ey), (ex - 16, ey - 9), (ex - 16, ey + 9)]
    else:
        points = [(ex, ey), (ex + 16, ey - 9), (ex + 16, ey + 9)]
    draw.polygon(points, fill="#" + color)


def create_diagram() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (1800, 1220), "#FFFFFF")
    draw = ImageDraw.Draw(image)

    title_font = pil_font(44, bold=True)
    subtitle_font = pil_font(24)
    draw.text((70, 55), "super-bot 架构导览图", fill="#" + COLORS["blue_dark"], font=title_font)
    draw.text(
        (70, 112),
        "自然语言消息 -> LLM 判断 -> 能力路由 -> 调用外部框架插件 -> 状态反馈/结果回传",
        fill="#" + COLORS["muted"],
        font=subtitle_font,
    )

    boxes = {
        "user": (70, 210, 390, 360, COLORS["gray_soft"], COLORS["blue"], "用户 / QQ 会话", "正常说话，例如：菲比，帮我画一只小猫"),
        "gate": (500, 210, 840, 360, COLORS["blue_soft"], COLORS["blue"], "会话入口层", "QQ 事件、前缀/唤醒词、权限、频率控制"),
        "llm": (950, 210, 1290, 360, COLORS["purple_soft"], COLORS["purple"], "LLM 决策中心", "判断要不要调用工具，并抽取意图与参数"),
        "registry": (1400, 210, 1730, 360, COLORS["green_soft"], COLORS["green"], "能力注册表", "知道哪个框架、哪个插件、用什么触发方式"),
        "router": (735, 500, 1075, 650, COLORS["yellow_soft"], COLORS["yellow"], "调用编排器", "生成任务、发送状态语、路由到目标框架"),
        "yunzai": (170, 790, 440, 930, COLORS["rose_soft"], COLORS["rose"], "Yunzai Bridge", "如 #bnn 绘图插件"),
        "astrbot": (545, 790, 815, 930, COLORS["blue_soft"], COLORS["blue"], "AstrBot Bridge", "后续接入能力"),
        "nonebot": (920, 790, 1190, 930, COLORS["purple_soft"], COLORS["purple"], "NoneBot Bridge", "后续接入能力"),
        "future": (1295, 790, 1565, 930, COLORS["green_soft"], COLORS["green"], "更多框架", "GSCore / 其他生态"),
        "result": (560, 1030, 1240, 1150, COLORS["gray_soft"], COLORS["blue_dark"], "结果与任务结束", "外部框架可直接发结果，super-bot 负责观察、记录并提示：任务结束..."),
    }

    for key, (x1, y1, x2, y2, fill, color, title, body) in boxes.items():
        rounded_box(draw, (x1, y1, x2, y2), fill)
        draw_centered_text(draw, (x1, y1, x2, y2), title, body, color)

    draw_arrow(draw, (390, 285), (500, 285))
    draw_arrow(draw, (840, 285), (950, 285))
    draw_arrow(draw, (1290, 285), (1400, 285))
    draw_arrow(draw, (1565, 360), (1075, 560))
    draw_arrow(draw, (905, 360), (905, 500))
    draw_arrow(draw, (735, 650), (305, 790))
    draw_arrow(draw, (835, 650), (680, 790))
    draw_arrow(draw, (935, 650), (1055, 790))
    draw_arrow(draw, (1035, 650), (1430, 790))
    draw_arrow(draw, (905, 930), (905, 1030))

    note_font = pil_font(22)
    rounded_box(draw, (70, 450, 550, 650), COLORS["gray_soft"])
    draw.text((100, 485), "不调用工具的路径", fill="#" + COLORS["blue_dark"], font=pil_font(26, bold=True))
    note_lines = [
        "如果只是普通聊天、闲聊、信息不足、",
        "置信度太低，LLM 返回 should_call=false，",
        "super-bot 不会每句话都触发外部插件。",
    ]
    y = 530
    for line in note_lines:
        draw.text((100, y), line, fill="#" + COLORS["ink"], font=note_font)
        y += 32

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


def create_docx() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    create_diagram()

    doc = Document()
    style_document(doc)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    title_run = title.add_run("super-bot 框架构想总结")
    set_run_font(title_run, size=24, bold=True, color=COLORS["blue_dark"])

    subtitle = doc.add_paragraph()
    subtitle_run = subtitle.add_run("面向多个 QQ 机器人框架的 LLM 自然语言调度中枢")
    set_run_font(subtitle_run, size=12, color=COLORS["muted"])

    meta = doc.add_paragraph()
    meta_run = meta.add_run("版本：概念归纳稿 v0.1    日期：2026-06-06")
    set_run_font(meta_run, size=10, color=COLORS["muted"])

    add_heading(doc, "1. 我对 super-bot 的核心理解", 1)
    add_paragraph(
        doc,
        "super-bot 不是单纯替代 Yunzai、NoneBot、AstrBot 等框架的新机器人，而是站在这些框架上层的“自然语言调度中枢”。"
        "它接收 QQ 聊天消息，通过 LLM 判断用户是否真的想调用某个能力；只有在需要调用工具时，才会把自然语言转换成目标框架能够识别的插件指令或 API 调用。",
    )
    add_paragraph(
        doc,
        "换句话说，用户不需要记住 #bnn、/draw、插件菜单或某个框架自己的命令格式。用户只需要像正常聊天一样说“菲比，帮我画一只小猫”，"
        "super-bot 负责理解、选择、转写、调度和收尾。",
    )

    add_heading(doc, "2. 目标交互效果", 1)
    add_paragraph(doc, "以绘图能力在 Yunzai 框架上的 #bnn 插件为例，理想流程是：")
    add_numbers(
        doc,
        [
            "用户发送：“菲比你去给我画一只小猫的图片吧！”",
            "super-bot 识别唤醒词“菲比”，进入任务分析，回复：“启动超级菲比...”",
            "LLM 判断这不是普通闲聊，而是一个绘图任务；从能力注册表里找到 Yunzai 上的绘图插件能力。",
            "super-bot 回复：“开始绘画...”，并把自然语言参数转成 Yunzai 能触发的命令，例如：#bnn 一只小猫的图片。",
            "Yunzai 收到命令后调用自己的绘图插件，结果可以由 Yunzai 插件直接发到对应群或好友。",
            "super-bot 观察到任务完成或达到收尾条件后，回复：“任务结束...”。",
        ],
    )

    add_heading(doc, "3. 架构导览图", 1)
    add_paragraph(doc, "下图表达的是 super-bot 的职责边界：它负责理解和调度，外部机器人框架负责执行已经存在的插件能力。")
    doc.add_picture(str(DIAGRAM_PATH), width=Inches(6.5))

    add_heading(doc, "4. 核心模块划分", 1)
    modules = [
        ("消息入口层", "接 QQ 事件、群/好友上下文、前缀或唤醒词，例如“菲比”；并做权限、频率、忽略规则。"),
        ("LLM 决策中心", "判断 should_call 是否为真；识别意图、参数、目标能力、置信度；低置信度时不调用或追问。"),
        ("能力注册表", "记录每个外部框架暴露了哪些能力，例如绘图、点歌、查资料、管理群等，以及触发模板。"),
        ("调用编排器", "生成任务 ID、发送状态语、选择桥接器、处理超时、失败、取消和收尾。"),
        ("框架桥接层", "把统一调用转换为 Yunzai、AstrBot、NoneBot、GSCore 等框架能理解的命令或 API。"),
        ("结果观察与回传", "支持两种模式：外部框架直接发结果，或结果回到 super-bot 后再统一发送。"),
        ("策略与审计", "限制敏感能力、记录调用链路、控制哪些群/用户能触发哪些插件。"),
    ]
    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    set_table_width(table)
    headers = table.rows[0].cells
    headers[0].text = "模块"
    headers[1].text = "职责"
    for cell in headers:
        set_cell_shading(cell, "F2F4F7")
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                set_run_font(run, bold=True, color=COLORS["blue_dark"])
    for module, desc in modules:
        row = table.add_row().cells
        row[0].text = module
        row[1].text = desc
        set_cell_width(row[0], 2200)
        set_cell_width(row[1], 7160)
        for cell in row:
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    set_run_font(run)

    add_heading(doc, "5. 能力注册表示例", 1)
    add_paragraph(doc, "为了让 LLM 能稳定选择插件，每个外部插件不只登记命令，还要登记“自然语言能力描述”。示例：")
    capability_table = doc.add_table(rows=1, cols=2)
    capability_table.style = "Table Grid"
    set_table_width(capability_table)
    capability_rows = [
        ("能力 ID", "image.draw"),
        ("所在框架", "yunzai-bot"),
        ("插件/触发方式", "#bnn {prompt}"),
        ("自然语言描述", "生成图片、画图、绘制角色、根据描述出图"),
        ("参数抽取", "prompt：用户想画的内容；style：可选风格；target：群或好友上下文"),
        ("结果模式", "framework_direct_send：Yunzai 插件直接把图片发到原会话"),
        ("权限策略", "只允许白名单群、主人或配置过的用户触发"),
    ]
    capability_table.rows[0].cells[0].text = "字段"
    capability_table.rows[0].cells[1].text = "示例值"
    for cell in capability_table.rows[0].cells:
        set_cell_shading(cell, "E8EEF5")
    for key, value in capability_rows:
        row = capability_table.add_row().cells
        row[0].text = key
        row[1].text = value
        set_cell_width(row[0], 2200)
        set_cell_width(row[1], 7160)
    for row in capability_table.rows:
        for cell in row.cells:
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    set_run_font(run)

    add_heading(doc, "6. LLM 不应每句话都调用工具", 1)
    add_paragraph(doc, "这是 super-bot 的关键点：LLM 不是收到消息就调用插件，而是先做决策。建议决策输出包含：")
    add_bullets(
        doc,
        [
            "should_call：是否需要调用外部工具。",
            "intent：用户意图，例如 image.draw。",
            "target_capability：命中的框架插件能力。",
            "confidence：置信度，低于阈值时不调用或追问。",
            "arguments：从自然语言中抽取出的调用参数。",
            "status_messages：本次任务要发送的状态语，例如“启动超级菲比...”“开始绘画...”“任务结束...”。",
            "fallback_reply：不调用工具时的普通回复。",
        ],
    )
    add_paragraph(
        doc,
        "典型不调用场景包括：普通闲聊、用户没有唤醒 super-bot、意图不明确、没有匹配能力、权限不足、能力风险过高、LLM 置信度不足。",
    )

    add_heading(doc, "7. 与其他框架的关系", 1)
    add_paragraph(
        doc,
        "Yunzai、AstrBot、NoneBot、GSCore 等框架在这个体系里不是竞争关系，而是“能力提供方”。它们继续运行自己的插件生态；"
        "super-bot 负责把自然语言请求转成这些生态已经能执行的触发方式。后续接入新框架时，只需要新增桥接器和能力描述，不需要重写 LLM 决策核心。",
    )

    add_heading(doc, "8. 首期建议实现范围", 1)
    add_bullets(
        doc,
        [
            "先完成 QQ 消息入口与唤醒词配置，例如默认“菲比”。",
            "建立本地能力注册表，支持手动登记 Yunzai 插件能力。",
            "实现 LLM 决策接口，先输出结构化 JSON 决策。",
            "实现 Yunzai Bridge，把 image.draw 转成 #bnn 类命令。",
            "实现任务生命周期状态语：启动、开始、完成、失败、超时。",
            "加入调用审计日志，记录“谁在何处触发了哪个框架的哪个插件”。",
        ],
    )

    add_heading(doc, "9. 需要你后续确认的问题", 1)
    add_bullets(
        doc,
        [
            "唤醒词是否固定为“菲比”，还是支持多个角色名和多套人格？",
            "没有唤醒词的消息是否完全忽略，还是允许群内连续对话上下文触发？",
            "外部框架结果优先直接发送，还是统一回到 super-bot 后发送？",
            "super-bot 是否需要保留短期任务记忆，例如“刚才那张图换成蓝色背景”？",
            "不同群、不同用户、不同能力是否需要独立权限配置？",
            "LLM 使用哪个服务商、是否需要支持多模型路由和备用模型？",
        ],
    )

    footer = doc.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer_run = footer.add_run("super-bot concept summary")
    set_run_font(footer_run, size=9, color=COLORS["muted"])

    doc.save(DOCX_PATH)


if __name__ == "__main__":
    create_docx()
    print(DOCX_PATH)
    print(DIAGRAM_PATH)
