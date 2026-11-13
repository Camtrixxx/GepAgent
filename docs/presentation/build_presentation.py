"""Build the four-slide GEP project briefing. All diagrams and text stay editable.

Run with a Python environment containing python-pptx:
    python docs/presentation/build_presentation.py
Screenshots and their provenance are in assets/. The slides use Noto Sans CJK SC.
"""
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt


HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
OUT = HERE / "gep_agent_briefing.pptx"
W, H = 13.333333, 7.5
FONT = "Noto Sans CJK SC"
C = {
    "bg": "F8F9F5", "white": "FFFFFF", "ink": "203F35",
    "green": "3E6B55", "dark": "183E32", "mint": "C8DDD0",
    "muted": "687A70", "line": "DCE5DC", "pale": "EDF3EB",
    "gold": "A16F2B", "warm": "FCF3E5", "light": "E4EEE6",
}

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(W), Inches(H)
prs.core_properties.title = "GEP 核算智能体｜项目汇报"
prs.core_properties.subject = "背景、界面展示、技术架构与功能"
prs.core_properties.author = "heyuhang"
prs.core_properties.keywords = "GEP, 双层架构, 自主核算, 玄女 embedding, 规划能力"
prs.core_properties.comments = "四页汇报；玄女反演尚未实现。截图来源与说明见演讲者备注。"


def color(value):
    return RGBColor.from_string(C.get(value, value))


def box(s, x, y, w, h, fill="white", stroke=None, radius=False, dash=False):
    sh = s.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
        Inches(x), Inches(y), Inches(w), Inches(h),
    )
    sh.fill.solid()
    sh.fill.fore_color.rgb = color(fill)
    if stroke:
        sh.line.color.rgb = color(stroke)
        sh.line.width = Pt(1)
        if dash:
            sh.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    else:
        sh.line.fill.background()
    if radius:
        sh.adjustments[0] = 0.12
    return sh


def txt(s, x, y, w, h, value, size=18, fill="ink", bold=False,
        align=PP_ALIGN.LEFT, valign=MSO_ANCHOR.TOP, spacing=1.15):
    sh = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = sh.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = valign
    for i, line in enumerate(value.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        p.space_before = p.space_after = Pt(0)
        r = p.add_run()
        r.text = line
        r.font.name = FONT
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color(fill)
        rpr = r._r.get_or_add_rPr()
        rpr.set("lang", "zh-CN")
        for tag in ("a:ea", "a:cs"):
            e = OxmlElement(tag)
            e.set("typeface", FONT)
            rpr.append(e)
    return sh


def line(s, x1, y1, x2, y2, fill="line", width=1.0, arrow=False, dash=False):
    sh = s.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2)
    )
    sh.line.color.rgb = color(fill)
    sh.line.width = Pt(width)
    if dash:
        sh.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    if arrow:
        e = OxmlElement("a:tailEnd")
        e.set("type", "triangle")
        e.set("w", "sm")
        e.set("len", "sm")
        sh.line._get_or_add_ln().append(e)
    return sh


def pill(s, x, y, w, value, fill="pale", ink="green", size=11):
    box(s, x, y, w, 0.29, fill, radius=True)
    txt(s, x, y + 0.015, w, 0.23, value, size, ink, align=PP_ALIGN.CENTER)


def slide(n, section, title=None, subtitle=None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = color("bg")
    txt(s, 0.65, 0.34, 8, 0.28, f"GEP 核算智能体  /  {section}", 11, "green", True)
    txt(s, 11.5, 0.32, 1.18, 0.28, f"{n:02d} / 04", 11, "muted", align=PP_ALIGN.RIGHT)
    if title:
        txt(s, 0.65, 0.85, 12, 0.58, title, 30, bold=True)
    if subtitle:
        txt(s, 0.67, 1.51, 12, 0.4, subtitle, 14.5, "muted")
    line(s, 0.65, 7.08, 12.68, 7.08)
    txt(s, 0.65, 7.19, 6, 0.2, "heyuhang  ·  项目汇报", 9, "muted")
    txt(s, 10.9, 7.19, 1.78, 0.2, "2026.11.11", 9, "muted", align=PP_ALIGN.RIGHT)
    return s


def notes(s, text):
    s.notes_slide.notes_text_frame.text = text


# 01 — The background slide doubles as the cover; there are exactly four slides.
s = slide(1, "背景")
box(s, 0, 0, 6.85, 7.5, "dark")
txt(s, 0.65, 0.34, 6, 0.28, "GEP 核算智能体  /  背景", 11, "mint", True)
txt(s, 0.65, 1.23, 6.0, 1.65, "让生态价值核算\n从一句提问开始", 37, "white", True, spacing=1.22)
txt(s, 0.68, 3.13, 5.6, 0.86,
    "把生态系统一年提供的服务，\n转化为有依据、可核对的价值表达。", 18, "light", spacing=1.45)
line(s, 0.7, 4.42, 1.18, 4.42, "mint", 2)
txt(s, 1.35, 4.24, 4.8, 0.8, "“这片森林，一年值多少钱？”", 20, "white", True)

txt(s, 7.48, 1.22, 5, 0.4, "从用户的三个难点出发", 21, bold=True)
for y, num, title, detail in [
    (2.05, "01", "资料分散", "网页、统计资料与标准，需要主动找齐。"),
    (3.16, "02", "方法专业", "地区、年份、单位与口径，需要正确匹配。"),
    (4.27, "03", "结果难复核", "来源、假设和计算步骤，需要一起呈现。"),
]:
    txt(s, 7.48, y + 0.015, 0.55, 0.35, num, 15, "green", True)
    txt(s, 8.12, y, 4.4, 0.38, title, 20, bold=True)
    txt(s, 8.12, y + 0.46, 4.4, 0.42, detail, 13.5, "muted")
    if num != "03":
        line(s, 8.12, y + 0.94, 12.55, y + 0.94)

box(s, 0.65, 5.72, 12.03, 0.95, "white", radius=True)
for i, (a, b) in enumerate([
    ("一句提问", "降低使用门槛"), ("自主找数", "连接公开资料"),
    ("按依据计算", "给出明确范围"), ("过程可查", "数字有据可循"),
]):
    x = 0.94 + i * 3.0
    txt(s, x, 5.91, 2.44, 0.31, a, 19, bold=True, align=PP_ALIGN.CENTER)
    txt(s, x, 6.31, 2.44, 0.24, b, 11.5, "muted", align=PP_ALIGN.CENTER)
    if i < 3:
        line(s, x + 2.48, 6.19, x + 2.81, 6.19, "green", 1.5, arrow=True)
txt(s, 0.65, 7.19, 6.0, 0.2, "heyuhang  ·  项目汇报", 9, "mint")
notes(s, """讲解建议（约45秒）：GEP关注生态系统一年提供的服务价值。普通用户往往只问‘这片森林值多少钱’，不会提供完整参数。本项目围绕资料分散、口径专业和难以复核三个问题，连接自然语言提问、公开资料检索、数值执行和来源追溯。目标是在证据与范围明确的条件下尽快给出可用结果；不把局部估算描述为完整GEP。
依据：docs/report/gep_agent_report.tex 第一章。
作者：heyuhang。""")


# 02 — Actual app screenshot, with a large readable result beside it.
s = slide(2, "界面展示", "答案看得见，依据也看得见",
          "在同一个对话里，查看检索记录、中文计算步骤和输入依据。")
box(s, 0.61, 2.0, 8.5, 4.91, "white", "line")
# Crop only outer whitespace: this is an actual application screenshot.
pic = s.shapes.add_picture(str(ASSETS / "workbench-calculation.png"),
                          Inches(0.66), Inches(2.05), Inches(8.4), Inches(4.81))
# Keep original proportions using a small vertical crop (source is 16:10).
pic.crop_top = 0.019
pic.crop_bottom = 0.065
pill(s, 0.85, 1.88, 2.02, "真实测试记录回放", size=10)

txt(s, 9.48, 2.1, 3.05, 0.38, "1200亩林地 · 固碳估算", 17, bold=True)
txt(s, 9.48, 2.56, 3.05, 0.5, "以2024年北京公开碳价为情景", 12, "muted")
txt(s, 9.48, 3.17, 1.35, 0.55, "3.93", 34, "green", True)
txt(s, 11.31, 3.17, 1.35, 0.55, "4.71", 34, "green", True)
line(s, 10.88, 3.47, 11.17, 3.47, "green", 1.6, arrow=True)
txt(s, 9.49, 3.88, 1.4, 0.25, "万元 / 年", 12, "muted")
txt(s, 11.32, 3.88, 1.4, 0.25, "万元 / 年", 12, "muted")
pill(s, 9.48, 4.32, 3.03, "碳价上涨20% → 年增约7,853元", size=10.4)
line(s, 9.48, 4.97, 12.51, 4.97)
for y, a, b in [
    (5.2, "看见过程", "搜索网页与阅读记录可展开"),
    (5.83, "读懂计算", "中文步骤 + 数值代入 + 单位"),
]:
    txt(s, 9.48, y, 3.03, 0.3, a, 16, bold=True)
    txt(s, 9.48, y + 0.35, 3.03, 0.28, b, 11.6, "muted")
txt(s, 9.48, 6.55, 3.15, 0.38, "参考参数估算；非地块实测或碳信用收入。", 9.5, "gold")
notes(s, """讲解建议（约60秒）：这是当前工作台的真实界面，使用2026年11月11日完成的Kimi K3.1 Pro真实会话记录回放。问题是：海淀有1200亩林地，年度固碳价值多少，碳价涨两成会怎样？结果约3.93万元/年，上涨后约4.71万元/年，增加7853.472元/年。用户可以展开检索、来源和中文计算步骤；截图聚焦计算卡片。
计算：1200÷15=80公顷；80×(0.758+0.448)×44÷12=353.76吨CO₂/年；353.76×111=39267.36元/年；111×1.2=133.2元/吨CO₂；353.76×133.2=47120.832元/年。
范围：假设用户给出的1200亩全部为森林；采用DB11/T 2059-2022参考固碳率及2024年北京配额线上成交均价111元/吨；属于参考参数估算，不代表地块实测、可交易碳信用或实际收入，不是完整森林价值。
截图说明：真实记录来源 logs/evaluations/20261111T080836Z/autonomous_project/。原输入在纯计算函数中确定性复算，补充中文标签后回放；未调用模型，未写正式数据库。详见assets/sources.json。问题与结果的另一张完整截图为assets/workbench-result.png。
价格来源：https://sthjj.beijing.gov.cn/bjhrb/index/xxgk69/zfxxgk43/fdzdgknr2/ywdt28/xwfb/743621262/index.html
标准：DB11/T 2059-2022 表E.7。
""")


# 03 — Two layers, one entry point; the planned extension stays in the core layer.
s = slide(3, "技术架构", "自主探索与确定性核算，各司其职",
          "双层架构：智能体负责理解与找数，核算层负责校验、执行和留痕。")
box(s, 0.65, 2.03, 12.03, 1.36, "pale", "line", radius=True)
txt(s, 0.92, 2.22, 2.1, 0.25, "上层", 11, "green", True)
txt(s, 0.92, 2.62, 2.1, 0.36, "交互与编排", 19, bold=True)
for x, w, a, b in [
    (3.24, 2.2, "对话工作台", "提问 · 结果 · 过程"),
    (5.96, 3.36, "nanobot + Kimi K3.1 Pro", "理解范围 · 选方法 · 调工具"),
    (9.84, 2.54, "公开资料", "搜索网页 · 阅读原文"),
]:
    box(s, x, 2.29, w, 0.83, "white", "line", radius=True)
    txt(s, x + 0.07, 2.43, w - 0.14, 0.25, a, 14.5, bold=True, align=PP_ALIGN.CENTER)
    txt(s, x + 0.07, 2.81, w - 0.14, 0.2, b, 10.5, "muted", align=PP_ALIGN.CENTER)
line(s, 5.45, 2.72, 5.94, 2.72, "green", 1.3, arrow=True)
line(s, 9.33, 2.72, 9.82, 2.72, "green", 1.3, arrow=True)

box(s, 0.65, 4.03, 12.03, 2.65, "pale", "line", radius=True)
txt(s, 0.92, 4.23, 2.1, 0.25, "下层 · gep_core", 11, "green", True)
txt(s, 0.92, 4.66, 2.1, 0.36, "确定性核算", 19, bold=True)
txt(s, 0.92, 5.28, 2.0, 0.75, "标准方法\n证据与状态", 13, "muted", spacing=1.65)
box(s, 3.24, 4.29, 6.04, 0.58, "white", "green", radius=True)
txt(s, 3.24, 4.43, 6.04, 0.27, "统一业务入口", 16, bold=True, align=PP_ALIGN.CENTER)
line(s, 4.32, 3.12, 4.32, 4.27, "green", 1.35, arrow=True)
pill(s, 3.53, 3.61, 1.6, "查询 / 修改", "bg", size=10)
line(s, 7.64, 3.12, 7.64, 4.27, "green", 1.35, arrow=True)
pill(s, 6.5, 3.61, 2.28, "MCP 接口 · 15个工具", "bg", size=10)

box(s, 3.24, 5.4, 2.2, 0.68, "white", "line", radius=True)
txt(s, 3.24, 5.57, 2.2, 0.29, "证据准入", 15, bold=True, align=PP_ALIGN.CENTER)
box(s, 6.35, 5.4, 2.93, 0.68, "white", "line", radius=True)
txt(s, 6.35, 5.57, 2.93, 0.29, "标准计算 / 辅助算术", 14.5, bold=True, align=PP_ALIGN.CENTER)
line(s, 4.32, 4.87, 4.32, 5.38, "green", 1.3, arrow=True)
pill(s, 3.89, 4.99, 0.85, "正式", "pale", size=9)
line(s, 5.44, 5.74, 6.33, 5.74, "green", 1.3, arrow=True)
line(s, 7.8, 4.87, 7.8, 5.38, "green", 1.3, arrow=True)
pill(s, 6.99, 4.99, 1.64, "试算 / 辅助", "pale", size=9)
txt(s, 3.25, 6.29, 6.03, 0.22,
    "方法库  ·  证据与参数  ·  计算与审计记录", 10.5, "muted", align=PP_ALIGN.CENTER)

# Dashed amber is reserved for the planned inversion data route.
box(s, 10.0, 3.58, 2.43, 0.37, "warm", "gold", radius=True, dash=True)
txt(s, 10.0, 3.64, 2.43, 0.22, "玄女 embedding 数据集", 10.2, "gold", True, align=PP_ALIGN.CENTER)
box(s, 9.98, 4.29, 2.45, 2.12, "warm", "gold", radius=True, dash=True)
txt(s, 10.12, 4.44, 2.17, 0.25, "规划 · 尚未实现", 11, "gold", True, align=PP_ALIGN.CENTER)
txt(s, 10.12, 4.91, 2.17, 0.33, "反演适配", 18, "gold", True, align=PP_ALIGN.CENTER)
txt(s, 10.13, 5.48, 2.15, 0.68,
    "校准 · 独立验证\n输出候选参数与区间", 11, "gold", align=PP_ALIGN.CENTER, spacing=1.65)
line(s, 11.2, 3.95, 11.2, 4.27, "gold", 1.3, arrow=True, dash=True)
line(s, 9.98, 4.58, 9.3, 4.58, "gold", 1.35, arrow=True, dash=True)
txt(s, 9.37, 4.83, 0.47, 0.64, "候选\n参数", 9, "gold", align=PP_ALIGN.CENTER)
notes(s, """讲解建议（约60秒）：系统保持两层。上层的对话工作台和nanobot/Kimi K3.1 Pro理解需求、检索公开资料并选择工具；下层gep_core统一管理方法、证据、状态和计算。MCP连接智能体与核算能力，是接口而非第三层。工作台查询与用户修改直接走同一个业务入口。
正式计算只使用满足准入条件的参数：状态S2或S5、校验V1、有效证据存在且数值非空。缺项保留未知。标准试算what_if和辅助算术calculate走独立的探索路径，不自动写入正式参数；图中的并行箭头表示这一边界。
玄女embedding尚未接入。计划将数据适配、标签校准、预测与独立验证作为核算层扩展，输出带单位、时空范围、区间与版本的候选参数，再送回统一入口接受规则处理；不直接写正式库，不增加第三个智能体层。目前没有反演数据规格或精度成果可报告。
实现：gep_web/app.py、gep_web/agent.py、gep_core/mcp_server.py、gep_core/service.py、gep_core/engine.py、gep_core/calculator.py。技术报告第二章及第五章。
""")


# 04 — Four concrete capabilities, with implementation scale and test evidence.
s = slide(4, "功能与验证", "从“帮我算算”，到有依据的结果",
          "自主完成检索、推导与情景比较，同时保留核算范围、假设和来源。")
features = [
    (0.65, 2.12, "01", "自主检索", "从宽泛问题出发，寻找公开数值，\n识别适用范围与核算方法。"),
    (6.83, 2.12, "02", "分层计算", "正式核算、标准试算、辅助推导分开，\n资料不齐时保留未知与部分结果。"),
    (0.65, 3.86, "03", "情景比较", "调整面积、价格等条件，\n比较价值变化与年度差额。"),
    (6.83, 3.86, "04", "全过程追溯", "查看网页、输入、单位与逐步代入，\n让每一个数字都有来处。"),
]
for x, y, n, title, body in features:
    box(s, x, y, 5.85, 1.47, "white", "line", radius=True)
    txt(s, x + 0.23, y + 0.23, 0.51, 0.34, n, 16, "green", True)
    txt(s, x + 0.92, y + 0.2, 4.5, 0.37, title, 21, bold=True)
    txt(s, x + 0.92, y + 0.77, 4.6, 0.55, body, 13.4, "muted", spacing=1.45)

box(s, 0.65, 5.72, 12.03, 0.88, "dark", radius=True)
for i, (num, unit) in enumerate([
    ("22", "有方法的科目"), ("65", "核算方法"),
    ("36", "参考表"), ("15", "MCP 工具"),
]):
    x = 0.96 + i * 3.0
    txt(s, x, 5.91, 0.81, 0.46, num, 27, "white", True)
    txt(s, x + 0.95, 6.08, 1.65, 0.25, unit, 12.5, "mint")
    if i < 3:
        line(s, x + 2.58, 5.95, x + 2.58, 6.38, "green")
txt(s, 0.66, 6.79, 12.03, 0.24,
    "已有验证记录：265项 Python 测试  ·  7项前端测试  ·  4个真实模型样本", 12, "muted")
notes(s, """讲解建议（约50秒）：当前可展示的闭环包括自主检索、分层计算、情景比较和全过程追溯。用户无需给出全部专业参数；系统可以检索公开资料和利用参考值估算，但需保留适用范围与假设。缺项不会自动当作零。
知识库已注册23个科目，其中22个有方法；共65个方法、36张参考表。MCP当前暴露15个工具。底部22是‘有方法的科目’，不是全部注册科目数量。
已有验证记录为265项Python测试、7项前端显示与事件流测试，以及4个真实K3.1 Pro样本。这些是当前功能运行与回归证据，不等同于所有场景的稳定通过率，也不证明数据来源经过完整认证。四个真实样本分别覆盖海淀森林固碳、1200亩项目涨价情景、已发布GEP-R引用及缺项边界。
当前结果中，正式结果、标准试算、辅助估算与已发布数字引用分别标识。未来工作为完成玄女数据契约、标签校准和独立验证后接入核算层，当前未实现反演。
依据：docs/report/gep_agent_report.tex 第六章；tests/acceptance/AUTONOMY_RESULTS.md；gep_core/mcp_server.py及标准知识库。
""")

assert len(prs.slides) == 4
# Suppress the default Office theme's shadows for a clean, flat visual language.
for s in prs.slides:
    for sh in s.shapes:
        sppr = sh._element.find(qn("p:spPr"))
        if sppr is not None:
            sppr.append(OxmlElement("a:effectLst"))
        for effect_ref in sh._element.iter(qn("a:effectRef")):
            effect_ref.set("idx", "0")
prs.save(OUT)
print(OUT)
