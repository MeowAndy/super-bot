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
DOCX_PATH = DOCS_DIR / "super-bot-framework-summary-v0.3.docx"
DIAGRAM_PATH = ASSETS_DIR / "super-bot-architecture-v0.3.png"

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
    image = Image.new("RGB", (2100, 1450), "#FFFFFF")
    draw = ImageDraw.Draw(image)

    draw.text((70, 55), "super-bot v0.3 架构导览图", fill="#" + COLORS["blue_dark"], font=pil_font(44, bold=True))
    draw.text((70, 112), "源码级插件学习 + 保守确认门 + 控制端 8612 + 多框架扫描适配器", fill="#" + COLORS["muted"], font=pil_font(23))

    boxes = {
        "user": (70, 195, 390, 330, COLORS["gray_soft"], COLORS["blue"], "用户 / QQ 会话", "菲比前缀，或句中提到菲比"),
        "trigger": (500, 195, 850, 330, COLORS["blue_soft"], COLORS["blue"], "精准触发门", "先判断是否真要菲比执行任务"),
        "confirm": (960, 195, 1310, 330, COLORS["yellow_soft"], COLORS["yellow"], "确认门", "句中提及默认二次确认；前缀也先判断再启动"),
        "llm": (1420, 195, 1770, 330, COLORS["purple_soft"], COLORS["purple"], "LLM 调度决策", "选择能力卡、参数、风险与执行方式"),
        "router": (1420, 410, 1770, 545, COLORS["yellow_soft"], COLORS["yellow"], "任务编排器", "确认后才发送：启动超级菲比..."),
        "delivery": (1785, 410, 2050, 545, COLORS["gray_soft"], COLORS["blue_dark"], "结果模式", "默认回传 super-bot；可切框架直发"),
        "index": (960, 410, 1310, 545, COLORS["green_soft"], COLORS["green"], "能力索引", "默认启用，可在控制端禁用/调权限"),
        "web": (70, 410, 850, 545, COLORS["blue_soft"], COLORS["blue_dark"], "Web 控制端：localhost:8612", "能力卡、扫描适配器、启停开关、权限、确认策略、日志 Trace、结果模式"),
        "yunzai": (90, 705, 410, 835, COLORS["rose_soft"], COLORS["rose"], "Yunzai Bridge", "转成 #bnn 等框架指令"),
        "astrbot": (520, 705, 840, 835, COLORS["blue_soft"], COLORS["blue"], "AstrBot Bridge", "接插件/命令/配置生态"),
        "nonebot": (950, 705, 1270, 835, COLORS["purple_soft"], COLORS["purple"], "NoneBot Bridge", "接 Python 插件生态"),
        "more": (1380, 705, 1700, 835, COLORS["green_soft"], COLORS["green"], "更多框架", "GSCore / Koishi / KiviBot / 小众框架"),
        "result": (1220, 925, 1970, 1055, COLORS["gray_soft"], COLORS["blue_dark"], "结果与收尾", "默认：框架回传 -> super-bot 发送 -> 任务结束...；直发模式不再收尾提示"),
        "framework": (70, 1190, 390, 1325, COLORS["rose_soft"], COLORS["rose"], "外部框架插件区", "新增/更新/删除插件"),
        "scanner": (500, 1190, 850, 1325, COLORS["blue_soft"], COLORS["blue"], "框架扫描适配器", "按框架语言和写法定制扫描策略"),
        "source": (960, 1190, 1310, 1325, COLORS["green_soft"], COLORS["green"], "源码级学习", "读取源码、README、帮助、菜单、配置、命令声明"),
        "card": (1420, 1190, 1770, 1325, COLORS["green_soft"], COLORS["green"], "能力卡生成", "功能、指令、参数、示例、风险、权限、版本指纹"),
    }

    for x1, y1, x2, y2, fill, color, title, body in boxes.values():
        rounded_box(draw, (x1, y1, x2, y2), fill)
        draw_centered_text(draw, (x1, y1, x2, y2), title, body, color)

    draw_arrow(draw, (390, 262), (500, 262))
    draw_arrow(draw, (850, 262), (960, 262))
    draw_arrow(draw, (1310, 262), (1420, 262))
    draw_arrow(draw, (1595, 330), (1595, 410))
    draw_arrow(draw, (1770, 477), (1785, 477))
    draw_arrow(draw, (1135, 410), (1135, 330))
    draw_arrow(draw, (850, 477), (960, 477))
    draw_arrow(draw, (1595, 545), (1595, 655))
    draw.line([(250, 655), (1595, 655)], fill="#" + COLORS["muted"], width=4)
    draw.line([(1915, 545), (1915, 890), (1730, 890)], fill="#" + COLORS["muted"], width=4)
    draw_arrow(draw, (1730, 890), (1730, 925))
    draw_arrow(draw, (250, 655), (250, 705))
    draw_arrow(draw, (680, 655), (680, 705))
    draw_arrow(draw, (1110, 655), (1110, 705))
    draw_arrow(draw, (1540, 655), (1540, 705))
    draw_arrow(draw, (1540, 835), (1540, 925))

    draw_arrow(draw, (390, 1258), (500, 1258))
    draw_arrow(draw, (850, 1258), (960, 1258))
    draw_arrow(draw, (1310, 1258), (1420, 1258))
    draw.line([(1595, 1190), (1595, 1095), (1135, 1095), (1135, 570)], fill="#" + COLORS["muted"], width=4)
    draw_arrow(draw, (1135, 570), (1135, 545))

    note_font = pil_font(21)
    rounded_box(draw, (70, 575, 850, 660), COLORS["gray_soft"])
    draw.text((95, 600), "关键词不是启动条件：只有判断 + 确认完成后，才发送“启动超级菲比...”。", fill="#" + COLORS["blue_dark"], font=note_font)
    rounded_box(draw, (70, 1070, 850, 1145), COLORS["yellow_soft"])
    draw.text((95, 1092), "新增插件默认启用，但可在 8612 控制端关闭能力、调权限、改确认策略。", fill="#" + COLORS["yellow"], font=note_font)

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
        set_cell_width(row[0], 1600)
        set_cell_width(row[1], 2500)
        set_cell_width(row[2], 5260)
    style_table_text(table)


def create_docx() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    create_diagram()

    doc = Document()
    style_document(doc)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    title_run = title.add_run("super-bot 框架构想总结 v0.3")
    set_run_font(title_run, size=24, bold=True, color=COLORS["blue_dark"])

    subtitle = doc.add_paragraph()
    subtitle_run = subtitle.add_run("新增：源码级插件学习、保守确认门、Web 控制端与多框架扫描适配器")
    set_run_font(subtitle_run, size=12, color=COLORS["muted"])

    meta = doc.add_paragraph()
    meta_run = meta.add_run("版本：概念归纳稿 v0.3    日期：2026-06-06")
    set_run_font(meta_run, size=10, color=COLORS["muted"])

    add_heading(doc, "1. v0.3 已确认产品决策", 1)
    add_bullets(
        doc,
        [
            "插件自动学习允许读取外部框架插件源码，不限于 README、帮助和菜单。",
            "新增插件学习完成后默认启用；super-bot 提供 Web 控制端进行禁用、权限、风险和结果模式管理。",
            "控制端默认端口为 8612，形态参考 AstrBot 的 WebUI：插件管理、可视化配置、命令管理、日志和 Trace。",
            "句中出现“菲比”时采用保守策略：先询问“你真的要我去做 xxx 吗？”，用户引用确认后才执行。",
            "菲比作为前缀时也不能直接启动工具；必须先判断真实工具意图，确认完成后才发送“启动超级菲比...”。",
            "外部框架结果默认不直接发到群/好友，而是回传 super-bot，由 super-bot 统一发送并回复“任务结束...”。框架直发作为可选开关，默认关闭。",
            "每个外部框架都需要独立的插件能力扫描适配器，因为语言、目录、命令注册方式和作者习惯都可能不同。",
        ],
    )

    add_heading(doc, "2. 源码级插件学习流水线", 1)
    add_paragraph(
        doc,
        "super-bot 的插件学习不是只看 README，而是面向“能力恢复”的源码级分析。扫描适配器先识别插件结构，再收集源码、配置、帮助、菜单、命令声明、正则匹配、权限声明和依赖信息，交给 LLM 生成能力卡。"
    )
    add_numbers(
        doc,
        [
            "框架扫描适配器发现插件新增、更新或删除，并计算版本指纹。",
            "源码采集器按框架规则读取插件入口、命令注册、事件处理器、配置 schema、帮助文本和 README。",
            "LLM 学习器总结插件全部能力、指令模板、参数抽取方式、自然语言触发描述、风险等级和示例映射。",
            "能力卡默认启用并写入能力索引；高风险能力可以默认启用但受权限、确认门和控制端策略限制。",
            "后续对话中 LLM 调度决策只从能力索引中选择，不临时盲猜外部框架指令。",
        ],
    )

    add_heading(doc, "3. 保守确认门与状态语规则", 1)
    add_paragraph(
        doc,
        "v0.3 的关键原则是：关键词不是启动条件，前缀也不是工具调用条件。任何状态语都必须在“触发判断 + 工具意图判断 + 确认门”之后才允许发送。"
    )
    add_two_col_table(
        doc,
        ("场景", "执行规则"),
        [
            ("菲比前缀", "先判断用户是否真的需要工具。如果只是聊天，普通回复；如果工具意图明确，再进入确认门或按配置自动确认，确认后才发送“启动超级菲比...”。"),
            ("句中提到菲比", "默认保守：先生成确认问题，例如“你真的要我去画一只小猫吗？”用户引用机器人消息并回复“去执行”“去吧”等确认词后才执行。"),
            ("普通提及菲比", "例如“我今天看到菲比这个名字”，不进入工具调用，不发送启动状态语。"),
            ("高风险能力", "即使默认启用，也必须通过权限、白名单或强制确认；控制端可以单独关闭。"),
        ],
        "E8EEF5",
    )

    add_heading(doc, "4. 结果发送模式", 1)
    add_two_col_table(
        doc,
        ("模式", "规则"),
        [
            ("默认：super-bot 统一发送", "外部框架执行完毕后把结果回传给 super-bot；super-bot 发送结果，再回复“任务结束...”。这是默认关闭直发时的行为。"),
            ("可选：外部框架直发", "用户在控制端打开后，Yunzai 等框架可以直接把结果发到原群/好友；这种模式下 super-bot 不再额外回复“任务结束...”。"),
            ("判断策略", "能力卡记录 result_mode，控制端可按全局、框架、插件、群、用户维度覆盖。"),
        ],
        "F2F4F7",
    )

    add_heading(doc, "5. Web 控制端设计", 1)
    add_paragraph(
        doc,
        "控制端默认监听 8612，目标不是做展示页，而是做运维工作台。参考 AstrBot 管理面板的方向，super-bot 控制端应优先提供这些能力："
    )
    add_bullets(
        doc,
        [
            "能力卡列表：查看自动学习出的插件功能、指令、参数、示例、风险和版本指纹。",
            "启用开关：新增插件默认启用，但可以按能力、插件、框架、群或用户关闭。",
            "扫描适配器管理：配置 Yunzai、AstrBot、NoneBot、GSCore、Koishi、KiviBot 等框架路径和扫描规则。",
            "确认策略：设置句中触发是否强制二次确认，前缀模式是否允许高置信低风险任务自动确认。",
            "结果模式：默认 super-bot 统一发送；可按插件开启外部框架直发。",
            "权限与风险：白名单、黑名单、主人权限、群权限、高危命令审核。",
            "日志与 Trace：查看 LLM 判断、能力匹配、确认门、桥接指令、结果回传和失败原因。",
            "插件学习队列：查看新增插件的学习进度、失败原因、重新扫描和重新学习按钮。",
        ],
    )

    add_heading(doc, "6. 架构导览图 v0.3", 1)
    add_paragraph(doc, "新版图加入了控制端 8612、源码级学习、确认门、结果发送模式和多框架扫描适配器。")
    doc.add_picture(str(DIAGRAM_PATH), width=Inches(6.5))

    add_heading(doc, "7. 框架扫描适配器策略", 1)
    add_three_col_table(
        doc,
        ("框架", "主要语言/生态", "扫描重点"),
        [
            ("Yunzai", "Node.js / JS", "plugins 目录、命令正则、插件索引、帮助文件、配置、事件处理逻辑。"),
            ("AstrBot", "Python / Agent", "插件目录、配置 schema、命令管理、WebUI 插件状态、工具调用相关定义。"),
            ("NoneBot", "Python / asyncio", "插件包、事件响应器、适配器、命令 matcher、权限和依赖注入参数。"),
            ("GSCore", "Python / Core", "插件服务配置、网页控制台配置、权限等级、AI 工具注册和插件帮助。"),
            ("Koishi", "TypeScript / Node.js", "插件包、指令注册、配置 schema、控制台扩展、服务依赖。"),
            ("KiviBot", "Node.js / QQ", "轻量插件结构、热重载、API 调用、QQ 消息式操作方式。"),
            ("小众框架", "未知", "通过新增扫描适配器扩展，不把未知框架硬编码到核心。"),
        ],
    )

    add_heading(doc, "8. 能力卡 v0.3 字段", 1)
    add_two_col_table(
        doc,
        ("字段", "说明"),
        [
            ("capability_id", "统一能力 ID，例如 image.draw、music.play、group.manage.ban。"),
            ("framework / adapter", "所属框架和扫描适配器，例如 yunzai、nonebot、koishi。"),
            ("source_paths", "参与学习的源码、README、帮助、菜单、配置文件路径。"),
            ("commands", "完整指令模板、正则触发、别名、命令头。"),
            ("natural_language_triggers", "自然语言触发语义，用于 LLM 路由。"),
            ("arguments_schema", "参数名、类型、必填项、默认值、抽取规则、澄清问题。"),
            ("confirmation_policy", "是否强制确认、哪些确认词有效、是否必须引用机器人确认消息。"),
            ("delivery_mode", "superbot_send 或 framework_direct_send，默认 superbot_send。"),
            ("enabled", "默认 true，可由 8612 控制端关闭。"),
            ("risk_level / permissions", "风险等级、权限等级、白名单、黑名单。"),
            ("version_fingerprint", "源码和配置摘要，用于判断是否需要重新学习。"),
        ],
        "E8EEF5",
    )

    add_heading(doc, "9. 当前纳入视野的框架与资料", 1)
    add_two_col_table(
        doc,
        ("框架", "资料地址"),
        [
            ("Yunzai 插件索引", "https://gitee.com/yhArcadia/Yunzai-Bot-plugins-index"),
            ("TRSS-Yunzai", "https://github.com/TimeRainStarSky/Yunzai"),
            ("AstrBot", "https://astrbot.app/ 与 https://docs.astrbot.app/en/use/webui.html"),
            ("NoneBot", "https://nonebot.dev/docs/"),
            ("GSUID Core", "https://docs.sayu-bot.com/Started/CoreConfig.html"),
            ("Koishi", "https://koishi.chat/zh-CN/guide/"),
            ("KiviBot", "https://kivi.dogxi.top/"),
        ],
        "F2F4F7",
    )

    add_heading(doc, "10. 首期实现范围更新", 1)
    add_bullets(
        doc,
        [
            "保留当前 super-bot 核心框架，新增 capabilities、scanner、learning、control、delivery 五个核心子系统。",
            "先实现 Yunzai 扫描适配器，支持源码级读取、命令抽取、能力卡生成和版本指纹。",
            "实现确认门：句中菲比默认二次确认；前缀菲比先判断工具意图，再按风险和配置确认。",
            "实现 8612 Web 控制端最小版：能力卡列表、启停开关、确认策略、结果模式、日志 Trace。",
            "结果模式默认 super-bot 发送；框架直发开关默认关闭。",
            "后续逐步补 AstrBot、NoneBot、GSCore、Koishi、KiviBot 和小众框架扫描适配器。",
        ],
    )

    footer = doc.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer_run = footer.add_run("super-bot concept summary v0.3")
    set_run_font(footer_run, size=9, color=COLORS["muted"])

    doc.save(DOCX_PATH)


if __name__ == "__main__":
    create_docx()
    print(DOCX_PATH)
    print(DIAGRAM_PATH)
