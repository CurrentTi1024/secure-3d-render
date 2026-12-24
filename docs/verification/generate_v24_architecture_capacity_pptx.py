"""Build an editable V2.4 supplemental deck from checked-in benchmark records."""

from __future__ import annotations

import json
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_CONNECTOR
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
P = ROOT / "docs" / "performance"
OLD = json.loads((P / "v24-g5-dense-two-source.json").read_text(encoding="utf8"))
DENSE = json.loads((P / "v25-dense-2048mib.json").read_text(encoding="utf8"))
MIX = json.loads((P / "v25-mixed-four-team-2048mib.json").read_text(encoding="utf8"))
OUT = ROOT / "docs" / "Robotic_Workshop_V24_Architecture_Capacity.pptx"

W, H = 13.333, 7.5
BG, WHITE, NAVY, MUTED, BORDER = "F5F7FA", "FFFFFF", "15334F", "51677C", "DCE4ED"
BLUE, PURPLE, TEAL, AMBER, RED = "276BA2", "6554A4", "147A6D", "C67B2C", "B94A45"
PALE_BLUE, PALE_PURPLE, PALE_TEAL, PALE_AMBER = "EAF3FB", "F0EDF9", "E7F5F1", "FCF0E3"
prs = Presentation()
prs.slide_width, prs.slide_height = Inches(W), Inches(H)


def color(hex_: str) -> RGBColor:
    return RGBColor.from_string(hex_)


def fill(shape, c: str | None, outline: str | None = None, width=1):
    if c:
        shape.fill.solid()
        shape.fill.fore_color.rgb = color(c)
    else:
        shape.fill.background()
    if outline:
        shape.line.color.rgb = color(outline)
        shape.line.width = Pt(width)
    else:
        shape.line.fill.background()
    return shape


def box(slide, x, y, w, h, c=WHITE, outline=BORDER, radius=True):
    kind = MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE if radius else MSO_AUTO_SHAPE_TYPE.RECTANGLE
    s = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    fill(s, c, outline)
    if radius:
        s.adjustments[0] = 0.13
    return s


def typography(run, size, c, bold=False):
    run.font.name = "Arial"
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color(c)
    rp = run._r.get_or_add_rPr()
    for tag, typeface in [("a:ea", "Microsoft YaHei"), ("a:cs", "Arial")]:
        node = rp.find(
            f"{{http://schemas.openxmlformats.org/drawingml/2006/main}}{tag.split(':')[1]}"
        )
        if node is None:
            node = OxmlElement(tag)
            rp.append(node)
        node.set("typeface", typeface)


def text(
    slide,
    x,
    y,
    w,
    h,
    value,
    size=13,
    c=NAVY,
    bold=False,
    align=PP_ALIGN.LEFT,
    anchor=MSO_ANCHOR.MIDDLE,
    margins=0.0,
):
    s = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = s.text_frame
    tf.clear()
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(margins)
    tf.vertical_anchor = anchor
    tf.word_wrap = True
    for i, line in enumerate(value.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(0)
        p.space_before = Pt(0)
        p.line_spacing = 1.0
        r = p.add_run()
        r.text = line
        typography(r, size, c, bold)
    return s


def line(slide, x1, y1, x2, y2, c=BLUE, width=1.6, arrow=False, dashed=False):
    s = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2)
    )
    s.line.color.rgb = color(c)
    s.line.width = Pt(width)
    if dashed:
        s.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    if arrow:
        ln = s._element.spPr.get_or_add_ln()
        tail = OxmlElement("a:tailEnd")
        tail.set("type", "triangle")
        tail.set("w", "sm")
        tail.set("len", "sm")
        ln.append(tail)
    return s


def route(slide, points, c=BLUE, width=1.6, dashed=False, arrow=True):
    for i, (a, b) in enumerate(zip(points, points[1:])):
        line(slide, *a, *b, c, width, arrow and i == len(points) - 2, dashed)


def pill(slide, x, y, w, h, value, c=BLUE, bg=PALE_BLUE, size=11.2):
    box(slide, x, y, w, h, bg, None)
    text(slide, x + 0.08, y, w - 0.16, h, value, size, c, True, PP_ALIGN.CENTER)


def frame(title, sub, n):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = color(BG)
    box(s, 0, 0, W, 0.055, TEAL, None, False)
    text(s, 0.44, 0.22, 12.43, 0.55, title, 27, NAVY, True)
    text(s, 0.46, 0.85, 12.42, 0.32, sub, 12.3, MUTED)
    line(s, 0.46, 7.13, 12.88, 7.13, BORDER, 0.8)
    text(
        s,
        0.46,
        7.19,
        11.6,
        0.20,
        "ROBOTIC WORKSHOP  |  V2.4  |  2026.12.24  |  INTERNAL TECHNICAL REVIEW",
        9,
        MUTED,
    )
    text(s, 12.25, 7.17, 0.6, 0.22, f"{n:02d}", 10, MUTED, True, PP_ALIGN.RIGHT)
    return s


def service(slide, x, y, w, h, n, title, desc, accent=BLUE):
    box(slide, x, y, w, h, WHITE, BORDER)
    box(slide, x + 0.12, y + 0.15, 0.37, 0.33, accent, None)
    text(slide, x + 0.12, y + 0.15, 0.37, 0.33, str(n), 11, WHITE, True, PP_ALIGN.CENTER)
    text(slide, x + 0.57, y + 0.105, w - 0.65, 0.39, title, 14.4, NAVY, True)
    text(slide, x + 0.18, y + 0.52, w - 0.36, h - 0.61, desc, 11.3, MUTED)


# Slide 1: all seven AP boxes are native editable shapes. Call arrows are also native.
s = frame(
    "七大服務與 Prompt Check 呼叫架構",
    "保護模型資料：瀏覽器只收 PNG 與 metadata；檢查同步、生成異步、Render 同步私網呼叫",
    1,
)
# Main boxes, routes are drawn first so they never cover card labels.
route(s, [(2.45, 3.01), (2.95, 3.01)], BLUE)
route(s, [(5.54, 2.98), (5.83, 2.98), (5.83, 1.78), (6.15, 1.78)], BLUE)
route(s, [(5.54, 3.12), (6.15, 3.12)], BLUE)
route(s, [(5.54, 3.29), (5.83, 3.29), (5.83, 4.47), (6.15, 4.47)], BLUE)
route(s, [(8.75, 1.78), (9.58, 1.78)], PURPLE)
route(s, [(8.75, 3.12), (9.58, 3.12)], PURPLE)
route(s, [(4.19, 3.78), (4.19, 5.47)], TEAL)
# Each Worker directly acquires the same PG admission authority.
route(s, [(6.15, 2.06), (5.99, 2.06), (5.99, 5.73), (5.54, 5.73)], TEAL, 1.25, True)
line(s, 6.15, 3.43, 5.99, 3.43, TEAL, 1.25, dashed=True)
route(s, [(9.58, 5.62), (8.94, 5.62), (8.94, 4.8), (8.75, 4.8)], TEAL, dashed=True)
# Direct precheck from API to Text2CAD service; isolated lower narrow lane.
route(
    s, [(5.25, 3.78), (5.25, 4.00), (9.18, 4.00), (9.18, 3.52), (9.58, 3.52)], AMBER, 2.0, True
)
# Provider terminal callbacks: one lane to Backend (source-bound).
route(
    s,
    [(12.70, 1.96), (12.98, 1.96), (12.98, 5.18), (5.70, 5.18), (5.70, 3.55), (5.54, 3.55)],
    PURPLE,
    1.2,
    True,
)
line(s, 12.70, 3.30, 12.98, 3.30, PURPLE, 1.2, dashed=True)
# Provider assigned received artifacts to private store, not browser.
route(s, [(12.42, 3.69), (12.42, 5.44)], TEAL, 1.3, True)
route(s, [(12.70, 2.10), (12.81, 2.10), (12.81, 5.85), (12.70, 5.85)], TEAL, 1.3, True)
route(s, [(2.95, 3.55), (2.75, 3.55), (2.75, 6.47), (10.40, 6.47), (10.40, 6.37)], TEAL, 1.4)
service(s, 0.36, 2.43, 2.09, 1.23, 1, "FrontEnd", "React / Axios\nCanvas 2D・PNG", BLUE)
service(
    s, 2.95, 2.43, 2.59, 1.35, 2, "Backend API", "SSO / 權限 / Job\n驗證資產・私網呼叫", BLUE
)
service(s, 6.15, 1.27, 2.60, 1.02, 3, "Image2CAD Worker", "PG 預占 / 分發", PURPLE)
service(s, 6.15, 2.61, 2.60, 1.02, 4, "Text2CAD Worker", "PG global / text cap", PURPLE)
service(s, 6.15, 4.08, 2.60, 0.95, 5, "Render Service", "VTK / CPU・FK / LOD", BLUE)
service(s, 9.58, 1.27, 3.12, 1.13, 6, "Image2CAD Service", "分割・GLB + 7 PNG", PURPLE)
service(s, 9.58, 2.61, 3.12, 1.09, 7, "Text2CAD Service", "生成 URDF ZIP + 7 PNG", PURPLE)
# Data services separate, not counted as APs.
box(s, 2.95, 5.44, 2.59, 0.93, PALE_TEAL, None)
text(s, 3.1, 5.49, 2.29, 0.3, "PostgreSQL", 15, TEAL, True)
text(s, 3.1, 5.85, 2.29, 0.34, "9 核心表 + 1 裁切暫存表", 11, MUTED)
box(s, 9.58, 5.44, 3.12, 0.93, PALE_TEAL, None)
text(s, 9.73, 5.49, 2.78, 0.3, "Private MinIO", 15, TEAL, True)
text(s, 9.73, 5.85, 2.78, 0.34, "原始模型・7 PNG・receipt", 11, MUTED)
text(s, 2.48, 2.61, 0.44, 0.28, "POST", 9, BLUE, True, PP_ALIGN.CENTER)
text(s, 8.80, 1.44, 0.73, 0.22, "execute", 9, PURPLE, True, PP_ALIGN.CENTER)
text(s, 8.80, 2.78, 0.73, 0.22, "execute", 9, PURPLE, True, PP_ALIGN.CENTER)
text(s, 5.92, 5.18, 2.88, 0.22, "claim / terminal callback", 10.3, PURPLE, True)
text(s, 6.28, 3.76, 2.67, 0.22, "直接 Prompt Check", 11.2, AMBER, True, PP_ALIGN.CENTER)
text(s, 6.17, 5.55, 2.67, 0.25, "選配私有衍生 cache", 10, TEAL)
text(s, 5.71, 5.87, 2.90, 0.22, "Workers 直接 PG 預占", 10.2, TEAL, True)
text(s, 5.92, 6.22, 3.10, 0.23, "Backend 私有資產讀寫", 10.4, TEAL, True)
# Compact direct prompt-check business strip.
box(s, 0.36, 1.28, 5.18, 0.88, PALE_AMBER, None)
text(s, 0.50, 1.36, 4.90, 0.28, "一鍵提交 Prompt → 即時檢查 → 通過才建 Job", 13, AMBER, True)
text(s, 0.50, 1.70, 4.90, 0.28, "10–60s 典型 / 75s deadline・失敗回饋不建 Job", 10.8, MUTED)
box(s, 0.36, 4.13, 2.09, 1.66, WHITE, BORDER)
text(s, 0.49, 4.22, 1.83, 0.26, "Prompt Check", 13.2, AMBER, True)
text(
    s,
    0.49,
    4.55,
    1.83,
    1.03,
    "不占生成 permit\n不持有 PG 連線\n新 Job 固定 URDF ZIP\n舊資產 GLB / URDF 相容",
    11,
    MUTED,
)
text(
    s,
    0.50,
    6.52,
    12.0,
    0.37,
    "接口：Backend /api/v1/job/text-create  →  私網 /api/v1/generation/prompt-check  →  Worker /api/v1/generation/execute；正式上游待聯調。",
    10.2,
    MUTED,
)


# Slide 2: native rectangles and edit-friendly text rather than a raster chart.
s = frame(
    "Render 容量：2 GiB 提供餘裕，CPU 仍為瓶頸",
    "本機：i5-12400F 6C/12T・32GiB RAM；4 × 1CPU / single in-flight・VTK llvmpipe（RTX 4070 未使用）",
    2,
)
box(s, 0.44, 1.34, 6.08, 4.60, WHITE, BORDER)
box(s, 6.70, 1.34, 6.18, 4.60, WHITE, BORDER)
text(s, 0.68, 1.51, 5.56, 0.34, "兩個合成 GLB：原始 1,996,570 面", 17, NAVY, True)
text(
    s,
    0.68,
    1.89,
    5.56,
    0.30,
    "同 runtime、顯示 983,040 面｜1GiB 舊資料 / 2GiB 新資料",
    11,
    MUTED,
)
text(s, 6.94, 1.51, 5.70, 0.34, "官方 URDF ＋ 合成 GLB（4 隊）", 17, NAVY, True)
text(
    s,
    6.94,
    1.89,
    5.70,
    0.30,
    "2GiB｜每 10 次含 1 次七視角 PNG｜0.5 / 1 / 2 RPS × 40s",
    11,
    MUTED,
)


def load_bar(slide, x, y, w, label, ok, fail, p95, peak=None):
    text(slide, x, y, w, 0.23, label, 11.5, NAVY, True)
    yb = y + 0.32
    total = ok + fail
    bar = w - 0.02
    box(slide, x, yb, bar, 0.23, "E8EDF3", None, False)
    if ok:
        box(slide, x, yb, bar * ok / total, 0.23, TEAL, None, False)
    if fail:
        box(slide, x + bar * ok / total, yb, bar * fail / total, 0.23, AMBER, None, False)
    label2 = f"{ok}/{total} OK   ·   {fail} 503   ·   p95 {p95 / 1000:.2f}s"
    if peak is not None:
        label2 += f"   ·   {peak:.0f} MiB"
    text(slide, x, yb + 0.27, w, 0.22, label2, 10.5, MUTED)


def counts(run):
    return run["counts"].get("200:0", 0), run["counts"].get("503:503", 0)


for y, label, row in [
    (2.30, "1 RPS · 1 GiB", OLD["runs"][0]),
    (3.14, "1 RPS · 2 GiB", DENSE["runs"][0]),
    (3.98, "2 RPS · 1 GiB", OLD["runs"][1]),
    (4.82, "2 RPS · 2 GiB", DENSE["runs"][1]),
]:
    load_bar(
        s,
        0.70,
        y,
        5.55,
        label,
        *counts(row),
        row["p95_ms"],
        max(c["peak_mib"] for c in row["cgroups"]),
    )
for y, row in zip([2.42, 3.45, 4.48], MIX["runs"], strict=True):
    load_bar(s, 6.96, y, 5.66, f"{row['offered_rps']:g} RPS", *counts(row), row["p95_ms"])
# Two key takeaway cards; clear distinction between high RAM margin and CPU bottleneck.
box(s, 0.44, 6.10, 6.08, 0.78, PALE_TEAL, None)
text(s, 0.64, 6.20, 2.12, 0.50, "1,167 MiB", 24, TEAL, True)
text(s, 2.82, 6.20, 3.48, 0.50, "最大 2GiB cgroup 峰值\n無 OOM；記憶體安全餘裕", 11, MUTED)
box(s, 6.70, 6.10, 6.18, 0.78, PALE_AMBER, None)
text(s, 6.90, 6.20, 1.65, 0.50, "0.5 RPS", 24, AMBER, True)
text(s, 8.56, 6.20, 4.08, 0.50, "混合負載已有 10% busy\n未證明 RAM 增加可加速", 11, MUTED)


# Slide 3: native bar charts for current LOD budget and transparent RPS arithmetic.
s = frame(
    "面數預算與 75 隊容量估算",
    "原始模型採權威資產；只在互動顯示時動態分配 GLB 代理面數，URDF 原生 link / joint 不降面",
    3,
)
# KPIs
for x, w, t, v, col, bg in [
    (0.44, 3.03, "原始 GLB / exact", "1M / source", BLUE, PALE_BLUE),
    (3.61, 3.03, "精確組裝 / exact", "1.5M / scene", BLUE, PALE_BLUE),
    (6.78, 3.03, "顯示原始 / proxy", "3M / scene", PURPLE, PALE_PURPLE),
    (9.95, 2.93, "實際顯示上限", "1M / scene", TEAL, PALE_TEAL),
]:
    box(s, x, 1.35, w, 0.84, bg, None)
    text(s, x + 0.14, 1.42, w - 0.28, 0.24, t, 10.8, col, True)
    text(s, x + 0.14, 1.70, w - 0.28, 0.38, v, 20, col, True)
# Left budget visual, right demand model
box(s, 0.44, 2.36, 7.06, 4.51, WHITE, BORDER)
box(s, 7.66, 2.36, 5.22, 4.51, WHITE, BORDER)
text(s, 0.68, 2.53, 6.60, 0.34, "原生 URDF 先保留，剩餘預算分配給 GLB", 16.3, NAVY, True)
box(s, 0.72, 2.98, 0.21, 0.19, TEAL, None, False)
text(s, 0.99, 2.95, 1.65, 0.26, "URDF 原生面", 10, MUTED)
box(s, 2.79, 2.98, 0.21, 0.19, BLUE, None, False)
text(s, 3.06, 2.95, 2.50, 0.26, "GLB 顯示預算", 10, MUTED)
# Native exact portion and remaining GLB face cap, scaled to 1M. Data checked in report.
for y, label, source, native, glb in [
    (3.31, "機台＋Nero＋夾爪", 1297111, 297413, 702587),
    (4.13, "機台＋B1", 1787105, 787407, 212593),
    (4.95, "機台＋雙 Nero＋夾爪", 1553596, 553898, 446102),
]:
    text(s, 0.70, y, 6.42, 0.23, f"{label}   原始 {source:,}", 11.5, NAVY, True)
    bar_width = 6.46
    box(s, 0.70, y + 0.31, bar_width * native / 1e6, 0.27, TEAL, None, False)
    box(
        s,
        0.70 + bar_width * native / 1e6,
        y + 0.31,
        bar_width * glb / 1e6,
        0.27,
        BLUE,
        None,
        False,
    )
    text(
        s,
        0.70,
        y + 0.61,
        6.42,
        0.19,
        f"{native:,} 保留  +  {glb:,} 上限  →  顯示約 1M",
        10.2,
        MUTED,
    )
box(s, 0.70, 5.87, 6.46, 0.45, PALE_AMBER, None)
text(
    s,
    0.80,
    5.91,
    6.23,
    0.34,
    "B1 + G1 原生 1,217,466 > 1M：業務碼 422 正確拒絕",
    11.1,
    AMBER,
    True,
)
text(
    s, 0.72, 6.40, 6.44, 0.25, "同來源重複實例需乘次數；精確量測不得使用顯示代理。", 10.2, MUTED
)
text(s, 7.90, 2.53, 4.73, 0.34, "不以 75 隊直接等於 75 併發", 16.3, NAVY, True)
text(s, 7.94, 3.02, 4.63, 0.52, "75 × 活躍比例 × 每隊編輯者 × 操作頻率", 14, BLUE, True)
box(s, 7.91, 3.68, 4.70, 0.74, PALE_BLUE, None)
text(s, 8.04, 3.78, 4.44, 0.25, "2% × 1 人 × 1/3 Hz", 12, BLUE, True)
text(s, 8.04, 4.05, 4.44, 0.22, "＝ 0.50 RPS（例示需求，非 SLA）", 12, NAVY, True)
box(s, 7.91, 4.53, 4.70, 1.02, PALE_TEAL, None)
text(s, 8.04, 4.61, 4.44, 0.28, "4 CPU × 60% / 4.89–5.46 core-s", 13, TEAL, True)
text(s, 8.04, 4.99, 4.44, 0.37, "0.44–0.49 RPS（算術估計）", 18, TEAL, True)
box(s, 7.91, 5.70, 4.70, 0.81, PALE_AMBER, None)
text(s, 8.04, 5.77, 4.44, 0.29, "建議 1 CPU request / 2GiB limit", 13, AMBER, True)
text(s, 8.04, 6.10, 4.44, 0.29, "CPU 擴展 / prewarm、代理 cache，先不提高面數", 10.5, MUTED)

text(s, 7.95, 6.59, 4.54, 0.20, "GLB 裁切預設停用；實體挖空仍屬實驗", 10.0, MUTED)

# Slide 4: real vertex-count sensitivity, all shapes and data labels editable.
VERTEX = json.loads((P / "vertex-budget-sweep-20261224.json").read_text(encoding="utf8"))
s = frame(
    "上游 25 萬 / 50 萬頂點：算圖負載實測",
    "point cloud 點數 ≠ 最終 GLB vertex ≠ 三角面；本次為合成 indexed mesh，非 AI 實際輸出",
    4,
)
box(s, 0.44, 1.38, 12.44, 4.79, WHITE, BORDER)
text(s, 0.68, 1.54, 11.8, 0.34, "單 CPU / 2GiB · 私有 HTTP + 真實 1000×700 PNG · 每場景 5 次熱測（p95=max）", 15, NAVY, True)
# Measured values populated only from the recorded JSON.
head = [(0.70, 2.70, "合成場景"), (3.34, 2.50, "原始面 → 顯示面"), (5.86, 2.63, "Warm p95（秒）"), (8.61, 1.10, "Cold（秒）"), (9.86, 1.24, "RSS MiB"), (11.18, 1.35, "Exact")]
for x, w, label in head:
    text(s, x, 2.01, w, 0.27, label, 11.0, MUTED, True)
line(s, 0.70, 2.32, 12.62, 2.32, BORDER, 0.8)
labels = ["1 × 25萬", "3 × 25萬（獨立）", "1 × 50萬（貼圖）", "2 × 50萬（獨立）", "3 × 50萬（同來源）"]
for i, (row, label) in enumerate(zip(VERTEX["cases"], labels, strict=True)):
    y = 2.43 + 0.64 * i
    original = row["scene_original_triangles"]
    rendered = row["display_cold"]["renderedTriangles"]
    warm = row["display_warm_p95_ms"] / 1000
    cold = row["display_cold"]["wall_ms"] / 1000
    rss = row["exact"]["server_rss_hwm_mib"]
    exact = row["exact"]["code"] == 0
    text(s, 0.70, y, 2.59, 0.40, label, 12.0, NAVY, True)
    text(s, 3.34, y, 2.49, 0.40, f"{original / 1e6:.2f}M → {rendered / 1e6:.2f}M", 12.0, NAVY)
    box(s, 5.86, y + 0.105, 1.66, 0.19, "E8EDF3", None, False)
    box(s, 5.86, y + 0.105, 1.66 * warm / 1.2, 0.19, TEAL if exact else BLUE, None, False)
    text(s, 7.59, y, 0.83, 0.40, f"{warm:.3f}", 11.4, NAVY, True)
    text(s, 8.61, y, 1.02, 0.40, f"{cold:.2f}", 11.8, AMBER if cold > 2 else NAVY, True)
    text(s, 9.86, y, 1.10, 0.40, f"{rss:.0f}", 12.0, NAVY)
    pill(s, 11.18, y + 0.05, 1.34, 0.31, "通過" if exact else "422 超限", TEAL if exact else AMBER, PALE_TEAL if exact else PALE_AMBER, 10.3)
    if i < 4:
        line(s, 0.70, y + 0.52, 12.62, y + 0.52, BORDER, 0.6)
peak = max(int(row["cgroup_after"]["memory.peak"]) / 2**20 for row in VERTEX["cases"])
text(s, 0.70, 5.76, 11.8, 0.22, f"cgroup peak 最大 {peak:.0f} MiB，無 OOM；RSS 為 native server high-water。5 次短測，不是正式 SLA。", 10.3, MUTED)
box(s, 0.44, 6.28, 6.08, 0.62, PALE_TEAL, None)
text(s, 0.62, 6.36, 5.74, 0.42, "建議先驗證 25 萬最終頂點：3 件已近 exact 150 萬面", 12.0, TEAL, True)
box(s, 6.70, 6.28, 6.18, 0.62, PALE_AMBER, None)
text(s, 6.89, 6.36, 5.80, 0.42, "50 萬單件可行；組裝須 LOD/隔離，不調高面數上限", 12.0, AMBER, True)

prs.save(OUT)
print(OUT)
