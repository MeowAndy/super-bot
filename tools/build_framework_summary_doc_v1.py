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
DOCX_PATH = DOCS_DIR / "super-bot-framework-summary-v1.docx"
DIAGRAM_PATH = ASSETS_DIR / "super-bot-architecture-v1.png"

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


def rounded_box(draw: ImageDraw.ImageDraw, xy: tuple[int, int, int, int], fill: str, outline: str = COLORS["border"]) -> None:
    draw.rounded_rectangle(xy, radius=18, fill="#" + fill, outline="#" + outline, width=2)


def draw_centered_text(draw: ImageDraw.ImageDraw, xy: tuple[int, int, int, int], title: str, body: str, title_color: str) -> None:
    x1, y1, x2, y2 = xy
    title_font = pil_font(24, bold=True)
    body_font = pil_font(18)
    max_width = x2 - x1 - 32
    title_lines = wrap_text(draw, title, title_font, max_width)
    body_lines = wrap_text(draw, body, body_font, max_width)
    total_height = len(title_lines) * 31 + len(body_lines) * 24 + 8
    y = y1 + ((y2 - y1) - total_height) // 2
    for line in title_lines:
        bbox = draw.textbbox((0, 0), line, font=title_font)
        draw.text((x1 + (x2 - x1 - (bbox[2] - bbox[0])) / 2, y), line, fill="#" + title_color, font=title_font)
        y += 31
    y += 8
    for line in body_lines:
        bbox = draw.textbbox((0, 0), line, font=body_font)
        draw.text((x1 + (x2 - x1 - (bbox[2] - bbox[0])) / 2, y), line, fill="#" + COLORS["ink"], font=body_font)
        y += 24


def draw_arrow(draw: ImageDraw.ImageDraw, start: tuple[int, int], end: tuple[int, int], color: str = COLORS["muted"]) -> None:
    draw.line([start, end], fill="#" + color, width=4)
    sx, sy = start
    ex, ey = end
    if abs(ex - sx) >= abs(ey - sy):
        points = [(ex, ey), (ex - 16, ey - 9), (ex - 16, ey + 9)] if ex >= sx else [(ex, ey), (ex + 16, ey - 9), (ex + 16, ey + 9)]
    else:
        points = [(ex, ey), (ex - 9, ey - 16), (ex + 9, ey - 16)] if ey >= sy else [(ex, ey), (ex - 9, ey + 16), (ex + 9, ey + 16)]
    draw.polygon(points, fill="#" + color)


def create_diagram() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (2200, 1520), "#FFFFFF")
    draw = ImageDraw.Draw(image)

    draw.text((70, 55), "super-bot v1 总体架构导览图", fill="#" + COLORS["blue_dark"], font=pil_font(44, bold=True))
    draw.text((70, 112), "融合 v0.1 基础定位、v0.2 自动学习、v0.3 源码学习/确认门/控制端", fill="#" + COLORS["muted"], font=pil_font(23))

    boxes = {
        "qq": (70, 190, 390, 325, COLORS["gray_soft"], COLORS["blue"], "QQ 消息入口", "群/好友消息、上下文、权限、频率控制"),
        "trigger": (500, 190, 850, 325, COLORS["blue_soft"], COLORS["blue"], "精准触发门", "菲比前缀或句中提及；先判断是否真要执行任务"),
        "confirm": (960, 190, 1310, 325, COLORS["yellow_soft"], COLORS["yellow"], "保守确认门", "句中提及默认二次确认；前缀也先判断再启动"),
        "llm": (1420, 190, 1770, 325, COLORS["purple_soft"], COLORS["purple"], "LLM 调度决策", "是否调用、选哪个能力、参数、风险、置信度"),
        "orchestrator": (1420, 400, 1770, 535, COLORS["yellow_soft"], COLORS["yellow"], "任务编排器", "确认后才发送状态语，管理任务生命周期"),
        "delivery": (1840, 400, 2130, 535, COLORS["gray_soft"], COLORS["blue_dark"], "结果发送模式", "默认回传 super-bot；可选框架直发"),
        "index": (960, 400, 1310, 535, COLORS["green_soft"], COLORS["green"], "能力索引", "能力卡、指令、参数、风险、权限、版本指纹"),
        "web": (70, 400, 850, 535, COLORS["blue_soft"], COLORS["blue_dark"], "Web 控制端 8612", "能力启停、权限、确认策略、结果模式、扫描适配器、日志 Trace"),
        "status": (70, 585, 850, 660, COLORS["gray_soft"], COLORS["blue_dark"], "状态语规则", "不是命中关键词就启动；确认调用后才说：启动超级菲比... / 开始... / 任务结束..."),
        "yunzai": (90, 745, 410, 875, COLORS["rose_soft"], COLORS["rose"], "Yunzai Bridge", "自然语言能力 -> #bnn 等框架指令"),
        "astrbot": (520, 745, 840, 875, COLORS["blue_soft"], COLORS["blue"], "AstrBot Bridge", "接插件、命令、WebUI 类配置生态"),
        "nonebot": (950, 745, 1270, 875, COLORS["purple_soft"], COLORS["purple"], "NoneBot Bridge", "接 Python matcher / adapter 生态"),
        "more": (1380, 745, 1700, 875, COLORS["green_soft"], COLORS["green"], "更多框架", "GSCore / Koishi / KiviBot / 小众框架"),
        "result": (1220, 960, 2030, 1090, COLORS["gray_soft"], COLORS["blue_dark"], "结果与收尾", "默认：框架回传 -> super-bot 发送 -> 任务结束...；直发模式不再收尾提示"),
        "frameworks": (70, 1230, 390, 1365, COLORS["rose_soft"], COLORS["rose"], "外部框架插件区", "新增、更新、删除已部署框架里的插件"),
        "scanner": (500, 1230, 850, 1365, COLORS["blue_soft"], COLORS["blue"], "插件能力扫描适配器", "每个框架独立维护，按语言和写法扫描"),
        "source": (960, 1230, 1310, 1365, COLORS["green_soft"], COLORS["green"], "源码级学习", "源码、README、帮助、菜单、配置、命令声明"),
        "card": (1420, 1230, 1770, 1365, COLORS["green_soft"], COLORS["green"], "能力卡生成", "功能、全部指令、参数、示例、风险、权限"),
    }
    for x1, y1, x2, y2, fill, color, title, body in boxes.values():
        rounded_box(draw, (x1, y1, x2, y2), fill)
        draw_centered_text(draw, (x1, y1, x2, y2), title, body, color)

    draw_arrow(draw, (390, 257), (500, 257))
    draw_arrow(draw, (850, 257), (960, 257))
    draw_arrow(draw, (1310, 257), (1420, 257))
    draw_arrow(draw, (1595, 325), (1595, 400))
    draw_arrow(draw, (1770, 467), (1840, 467))
    draw_arrow(draw, (1135, 400), (1135, 325))
    draw_arrow(draw, (850, 467), (960, 467))

    draw_arrow(draw, (1595, 535), (1595, 700))
    draw.line([(250, 700), (1595, 700)], fill="#" + COLORS["muted"], width=4)
    draw_arrow(draw, (250, 700), (250, 745))
    draw_arrow(draw, (680, 700), (680, 745))
    draw_arrow(draw, (1110, 700), (1110, 745))
    draw_arrow(draw, (1540, 700), (1540, 745))
    draw_arrow(draw, (1540, 875), (1540, 960))
    draw.line([(1985, 535), (1985, 925), (1780, 925)], fill="#" + COLORS["muted"], width=4)
    draw_arrow(draw, (1780, 925), (1780, 960))

    draw_arrow(draw, (390, 1298), (500, 1298))
    draw_arrow(draw, (850, 1298), (960, 1298))
    draw_arrow(draw, (1310, 1298), (1420, 1298))
    draw.line([(1595, 1230), (1595, 1145), (1135, 1145), (1135, 535)], fill="#" + COLORS["muted"], width=4)
    draw_arrow(draw, (1135, 560), (1135, 535))

    note_font = pil_font(21)
    rounded_box(draw, (70, 1115, 850, 1188), COLORS["yellow_soft"])
    draw.text((95, 1138), "新增插件学习完成后默认启用，但可在 8612 控制端禁用、调权限、改确认策略。", fill="#" + COLORS["yellow"], font=note_font)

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


def add_three_col_table(doc: Document, headers: tuple[str, str, str], rows: list[tuple[str, str, str]]) -> None:
    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    set_table_width(table)
    for i, text in enumerate(headers):
        table.rows[0].cells[i].text = text
        set_cell_shading(table.rows[0].cells[i], "E8EEF5")
    for a, b, c in rows:
        row = table.add_row().cells
        row[0].text = a
        row[1].text = b
        row[2].text = c
        set_cell_width(row[0], 1700)
        set_cell_width(row[1], 2300)
        set_cell_width(row[2], 5360)
    style_table_text(table)


def create_docx() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    create_diagram()

    doc = Document()
    style_document(doc)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    title_run = title.add_run("super-bot 框架构想最终总纲 v1")
    set_run_font(title_run, size=24, bold=True, color=COLORS["blue_dark"])

    subtitle = doc.add_paragraph()
    subtitle_run = subtitle.add_run("融合 v0.1、v0.2、v0.3：LLM 自然语言调度中枢 + 自动插件学习 + 多框架控制与调用")
    set_run_font(subtitle_run, size=12, color=COLORS["muted"])

    meta = doc.add_paragraph()
    meta_run = meta.add_run("版本：总体方案 v1    日期：2026-06-06")
    set_run_font(meta_run, size=10, color=COLORS["muted"])

    add_heading(doc, "1. 总体定位", 1)
    add_paragraph(
        doc,
        "super-bot 不是单纯替代 Yunzai、AstrBot、NoneBot、GSCore、Koishi、KiviBot 等框架的新机器人，而是站在它们上层的 LLM 自然语言调度中枢。"
        "用户用正常语言提出请求，super-bot 判断是否需要调用外部框架能力；如果需要，再选择对应框架、对应插件、对应指令或 API，并管理任务状态、权限和结果回传。"
    )
    add_paragraph(
        doc,
        "核心目标是让用户不需要记住 #bnn、/draw、插件菜单或各框架指令格式。比如用户说“菲比，帮我画一只小猫”，super-bot 能理解这是绘图任务，"
        "找到 Yunzai 上的绘图插件，把自然语言转为 #bnn 一类指令，并按配置完成结果发送和收尾。"
    )

    add_heading(doc, "2. v0.1-v0.3 融合要点", 1)
    add_three_col_table(
        doc,
        ("来源版本", "核心内容", "进入 v1 后的定位"),
        [
            ("v0.1", "LLM 调度中枢、跨框架插件调用、任务状态语、Yunzai 绘图示例。", "作为运行时调用主流程。"),
            ("v0.2", "新增插件自动发现/学习、能力卡、能力索引、双模式精准唤醒。", "作为能力维护与触发判断主流程。"),
            ("v0.3", "源码级学习、默认启用、8612 控制端、保守确认门、结果模式、扫描适配器。", "作为管理、安全和落地策略。"),
        ],
    )

    add_heading(doc, "3. 用户交互主流程", 1)
    add_numbers(
        doc,
        [
            "用户发送消息，可能是“菲比帮我画一只猫”，也可能是在句中提到菲比。",
            "精准触发门判断这句话是不是在请求菲比执行任务，而不是普通提及。",
            "确认门判断是否需要二次确认；句中提及默认保守确认，前缀模式也先判断真实工具意图。",
            "LLM 调度决策读取能力索引，输出 should_call、intent、target_capability、arguments、confidence、risk_level。",
            "只有确认调用后，任务编排器才发送“启动超级菲比...”“开始绘画...”等状态语。",
            "框架桥接器把统一能力调用转换为目标框架指令或 API，例如 Yunzai 的 #bnn {prompt}。",
            "结果默认回传给 super-bot，由 super-bot 发送并回复“任务结束...”；如果开启框架直发，则不再额外收尾提示。",
        ],
    )

    add_heading(doc, "4. 精准触发与确认门", 1)
    add_two_col_table(
        doc,
        ("场景", "规则"),
        [
            ("菲比作为前缀", "进入 LLM 判断，但不是每次都触发工具；如果只是聊天，普通回复。只有真实工具意图明确后，才继续确认和执行。"),
            ("句中出现菲比", "默认偏保守。先问“你真的要我去做 xxx 吗？”，用户引用该确认消息并回复“去执行”“去吧”等确认词后才执行。"),
            ("普通提及菲比", "例如“我今天看到菲比这个名字”，不启动任务，不发送“启动超级菲比...”。"),
            ("状态语发送", "必须在 should_call=true、能力匹配、权限通过、确认完成后才发送。"),
        ],
        "E8EEF5",
    )

    add_heading(doc, "5. 插件自动发现与源码级学习", 1)
    add_paragraph(
        doc,
        "当外部框架已经部署并安装大量插件后，super-bot 需要持续跟上插件变化。新增、更新或删除插件时，扫描适配器生成变化事件，源码级学习器读取插件源码、README、帮助、菜单、配置、命令声明和权限逻辑，生成结构化能力卡。"
    )
    add_bullets(
        doc,
        [
            "学习范围允许包含源码，不只读取 README/帮助/菜单。",
            "学习结果默认启用，但可以在 Web 控制端关闭、降权或改确认策略。",
            "每个框架需要独立扫描适配器，因为语言、目录结构、命令注册方式和作者习惯不同。",
            "能力卡写入能力索引后，下次对话即可被 LLM 调度决策使用。",
            "插件更新时通过版本指纹触发重新学习；插件删除时对应能力禁用或标记不可用。",
        ],
    )

    add_heading(doc, "6. 能力卡字段", 1)
    add_two_col_table(
        doc,
        ("字段", "说明"),
        [
            ("capability_id", "统一能力 ID，例如 image.draw、music.play、group.manage.ban。"),
            ("framework / adapter", "能力所属框架和扫描适配器，例如 yunzai、astrbot、nonebot、koishi。"),
            ("source_paths", "参与学习的源码、README、帮助、菜单、配置文件路径。"),
            ("commands", "完整指令模板、正则触发、别名、命令头，例如 #bnn {prompt}。"),
            ("natural_language_triggers", "自然语言触发语义，例如画图、出图、生成图片。"),
            ("arguments_schema", "参数名、类型、必填项、默认值、抽取规则、澄清问题。"),
            ("confirmation_policy", "是否强制确认、哪些确认词有效、是否必须引用机器人确认消息。"),
            ("delivery_mode", "默认 superbot_send，可改为 framework_direct_send。"),
            ("enabled", "默认 true，可由 8612 控制端关闭。"),
            ("risk_level / permissions", "风险等级、权限等级、白名单、黑名单、高危审核策略。"),
            ("version_fingerprint", "源码和配置摘要，用于判断是否需要重新学习。"),
        ],
        "F2F4F7",
    )

    add_heading(doc, "7. 结果发送模式", 1)
    add_two_col_table(
        doc,
        ("模式", "规则"),
        [
            ("默认：super-bot 统一发送", "外部框架执行后把结果回传给 super-bot；super-bot 发送结果并回复“任务结束...”。"),
            ("可选：外部框架直发", "控制端开启后，Yunzai 等框架可直接发到原群/好友；super-bot 不再额外回复“任务结束...”。"),
            ("配置层级", "支持按全局、框架、插件、能力、群、用户维度覆盖结果模式。"),
        ],
        "E8EEF5",
    )

    add_heading(doc, "8. Web 控制端 8612", 1)
    add_paragraph(
        doc,
        "super-bot 需要一个类似 AstrBot WebUI 的网页控制端，默认端口 8612。它不是展示页，而是运维工作台，用来管理自动学习出的能力、扫描适配器、权限、确认策略、结果模式和调用 Trace。"
    )
    add_bullets(
        doc,
        [
            "能力卡列表：查看功能、指令、参数、自然语言触发语义、风险、权限和版本指纹。",
            "启停开关：新增插件默认启用，但可以按能力、插件、框架、群或用户关闭。",
            "扫描适配器管理：配置各框架路径、扫描策略、重扫、重新学习。",
            "确认策略：设置句中提及强制二次确认，前缀模式是否允许低风险自动确认。",
            "结果模式：默认 super-bot 统一发送，可按插件开启外部框架直发。",
            "权限与风险：白名单、黑名单、主人权限、群权限、高危命令审核。",
            "日志与 Trace：查看 LLM 判断、能力匹配、确认门、桥接指令、结果回传、失败原因。",
        ],
    )

    add_heading(doc, "9. 总体架构导览图", 1)
    add_paragraph(doc, "下图是 v1 总体图，把运行时调用、能力学习、控制端管理、结果模式和多框架桥接放在同一张图里。")
    doc.add_picture(str(DIAGRAM_PATH), width=Inches(6.5))

    add_heading(doc, "10. 多框架扫描适配器", 1)
    add_three_col_table(
        doc,
        ("框架", "生态", "扫描重点"),
        [
            ("Yunzai", "Node.js / JS", "插件目录、命令正则、插件索引、帮助文件、配置、事件处理逻辑。"),
            ("AstrBot", "Python / Agent", "插件目录、配置 schema、命令管理、WebUI 插件状态、工具调用相关定义。"),
            ("NoneBot", "Python / asyncio", "插件包、事件响应器、适配器、命令 matcher、权限和依赖注入参数。"),
            ("GSUID Core", "Python / Core", "插件服务配置、控制台配置、权限等级、AI 工具注册和插件帮助。"),
            ("Koishi", "TypeScript / Node.js", "插件包、指令注册、配置 schema、控制台扩展、服务依赖。"),
            ("KiviBot", "Node.js / QQ", "轻量插件结构、热重载、API 调用、QQ 消息式操作方式。"),
            ("小众框架", "未知", "通过新增扫描适配器扩展，不把未知框架硬编码进核心。"),
        ],
    )

    add_heading(doc, "11. 当前框架资料", 1)
    add_two_col_table(
        doc,
        ("框架", "资料地址"),
        [
            ("Yunzai 插件索引", "https://gitee.com/yhArcadia/Yunzai-Bot-plugins-index"),
            ("TRSS-Yunzai", "https://github.com/TimeRainStarSky/Yunzai"),
            ("AstrBot", "https://astrbot.app/"),
            ("AstrBot WebUI", "https://docs.astrbot.app/use/webui.html"),
            ("NoneBot", "https://nonebot.dev/docs/"),
            ("GSUID Core", "https://docs.sayu-bot.com/Started/CoreConfig.html"),
            ("Koishi", "https://koishi.chat/zh-CN/guide/"),
            ("KiviBot", "https://kivi.dogxi.top/"),
        ],
        "F2F4F7",
    )

    add_heading(doc, "12. 核心模块拆分建议", 1)
    add_two_col_table(
        doc,
        ("模块", "职责"),
        [
            ("core", "事件、消息、Bot、任务、配置、生命周期。"),
            ("llm", "触发判断、确认门、能力选择、参数抽取、结构化决策。"),
            ("capabilities", "能力卡、能力索引、权限、风险、版本指纹。"),
            ("scanners", "各外部框架的插件扫描适配器。"),
            ("learning", "源码级学习、能力卡生成、重新学习队列。"),
            ("bridges", "把统一能力调用转换为 Yunzai、AstrBot、NoneBot 等框架指令/API。"),
            ("delivery", "结果回传、super-bot 统一发送、框架直发策略。"),
            ("control", "8612 Web 控制端、日志、Trace、策略配置。"),
            ("audit", "调用审计、权限命中、失败原因、安全记录。"),
        ],
        "E8EEF5",
    )

    add_heading(doc, "13. 首期落地路线", 1)
    add_numbers(
        doc,
        [
            "保留当前 super-bot core / adapters / plugins 分层，新增 capabilities、llm、scanners、learning、bridges、delivery、control 子系统。",
            "先实现 Yunzai 扫描适配器，支持源码级读取、命令抽取、能力卡生成和版本指纹。",
            "实现精准触发门与确认门：句中菲比默认二次确认，前缀菲比先判断真实工具意图。",
            "实现能力索引和最小能力卡 JSON 存储，新增插件学习完成后默认 enabled=true。",
            "实现 Yunzai Bridge，把 image.draw 转换成 #bnn {prompt} 一类指令。",
            "实现结果默认回传 super-bot 统一发送；框架直发作为关闭状态的可选开关。",
            "实现 8612 Web 控制端最小版：能力列表、启停、权限、确认策略、结果模式、日志 Trace。",
            "后续逐步补 AstrBot、NoneBot、GSUID Core、Koishi、KiviBot 和小众框架扫描适配器。",
        ],
    )

    add_heading(doc, "14. v1 结论", 1)
    add_paragraph(
        doc,
        "v1 的 super-bot 是一个可持续学习外部框架插件生态的上层智能调度系统。它的价值不是抢走外部框架插件生态，而是把这些生态统一成用户能自然调用的能力网络。"
        "最终体验是：用户自然说话，super-bot 精准判断、必要时确认、选择能力、调用框架、管理结果，并且随着外部框架插件更新自动跟上。"
    )

    footer = doc.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer_run = footer.add_run("super-bot framework summary v1")
    set_run_font(footer_run, size=9, color=COLORS["muted"])

    doc.save(DOCX_PATH)


if __name__ == "__main__":
    create_docx()
    print(DOCX_PATH)
    print(DIAGRAM_PATH)
