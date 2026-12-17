import copy
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from PIL import Image

TPL = '/tmp/s3338/tpl.pptx'
OUT = '/Users/thomaschung/blob-space/3338b726-2982-4521-b295-d55ec1a95e16/thesis-poster/Chung_CPSC4900_Poster.pptx'
IMG = '/tmp/s3338/build/img/'
UNDERLINE = '/tmp/s3338/tplx/ppt/media/image1.png'

NAVY = RGBColor(0x00, 0x20, 0x60)
RED = RGBColor(0xC0, 0x00, 0x00)
INK = RGBColor(0x1F, 0x1F, 0x1F)
MUTED = RGBColor(0x55, 0x55, 0x55)
HEAD = 'Arial'
BODY = 'Arial'
BS = 5.8     # body pt
SS = 4.9     # small pt
LINE = 1.3   # line pitch as multiple of size (exact)

prs = Presentation(TPL)
s = prs.slides[0]

# keep title, author line, both logos; drop the placeholder content
keep_ids = {130, 3, 27, 28}
for sh in list(s.shapes):
    if sh.shape_id not in keep_ids:
        sh._element.getparent().remove(sh._element)

def set_text(shape, text, size=None):
    p = shape.text_frame.paragraphs[0]
    runs = p.runs
    runs[0].text = text
    for r in runs[1:]:
        r._r.getparent().remove(r._r)
    for extra in shape.text_frame.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    if size:
        runs[0].font.size = Pt(size)

for sh in s.shapes:
    if sh.shape_id == 130:
        tf = sh.text_frame
        set_text(sh, 'Signal or Noise', 22); sh.text_frame.paragraphs[0].runs[0].font.name = 'Arial'
        p2 = copy.deepcopy(tf.paragraphs[0]._p)
        tf._txBody.append(p2)
        para = tf.paragraphs[1]
        para.runs[0].text = 'An Empirical and Machine Learning Evaluation of Technical Trading Strategies'
        para.runs[0].font.size = Pt(12.5); para.runs[0].font.name = 'Arial'
        sh.top = Inches(0.08); sh.height = Inches(0.85)
    if sh.shape_id == 3:
        set_text(sh, 'Thomas Chung, Department of Computer Science  ·  Advisor: Timos Antonopoulos, Department of Computer Science, Yale University', 8.5); sh.text_frame.paragraphs[0].runs[0].font.name = 'Arial'
        sh.top = Inches(0.86); sh.left = Inches(1.2); sh.width = Inches(7.6)

def run(p, text, size=BS, bold=False, italic=False, color=INK, font=BODY):
    r = p.add_run(); r.text = text
    f = r.font; f.size = Pt(size); f.bold = bold; f.italic = italic
    f.color.rgb = color; f.name = font
    return r

def rich(p, spec, size=BS, color=INK):
    # spec: list of (text, style) with style in '', 'b', 'i'
    for t, st in spec:
        run(p, t, size=size, bold='b' in st, italic='i' in st, color=color)

def textbox(x, y, w, h):
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame; tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.02)
    tf.margin_top = tf.margin_bottom = Inches(0.0)
    return tb, tf

from PIL import ImageFont
_F = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', 100)
def est_lines(text, size, width, indent=0):
    avail = (width - indent - 0.06) * 72 * 0.97
    words = text.split(' ')
    lines, cur = 1, ''
    for wd in words:
        t = (cur + ' ' + wd) if cur else wd
        if _F.getlength(t) / 100 * size * 1.04 > avail and cur:
            lines += 1; cur = wd
        else:
            cur = t
    return lines

def header(col, y, text):
    x, w = col
    tb, tf = textbox(x, y, w, 0.25)
    p = tf.paragraphs[0]
    run(p, text.upper(), size=9, bold=True, color=NAVY, font=HEAD)
    s.shapes.add_picture(UNDERLINE, Inches(x + 0.03), Inches(y + 0.2), Inches(0.5), Inches(0.04))
    return y + 0.29

def para_block(col, y, items, size=BS, color=INK, bullet=None, gap=0.03, bullet_color=NAVY, indent=0.1):
    """items: list of spec lists (each a paragraph)."""
    x, w = col
    lines = 0
    for spec in items:
        txt = ''.join(t for t, _ in spec)
        lines += est_lines(txt, size, w, indent if bullet else 0)
    lh = size * LINE / 72
    h = lines * lh + gap * len(items)
    tb, tf = textbox(x, y, w, h)
    first = True
    for spec in items:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.line_spacing = Pt(size * LINE)
        p.space_after = Pt(gap * 72)
        if bullet:
            pPr = p._p.get_or_add_pPr()
            pPr.set('marL', str(int(Inches(indent)))); pPr.set('indent', str(-int(Inches(indent))))
            run(p, bullet + ' ', size=size, bold=True, color=bullet_color)
        rich(p, spec, size=size, color=color)
    return y + h

def picture(col, y, name, width=None, center=True):
    x, w = col
    W = width or w
    im = Image.open(IMG + name)
    h = W * im.height / im.width
    xx = x + (w - W) / 2 if center else x
    s.shapes.add_picture(IMG + name, Inches(xx), Inches(y), Inches(W), Inches(h))
    return y + h

def caption(col, y, text):
    return para_block(col, y, [[(text, 'i')]], size=SS, color=MUTED)

def charttitle(col, y, text):
    x, w = col
    tb, tf = textbox(x, y, w, 0.22)
    p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
    run(p, text.upper(), size=8.5, bold=True, color=RED, font=HEAD)
    return y + 0.19

C1 = (0.17, 3.12); C2 = (3.44, 3.12); C3 = (6.71, 3.12)
TOP = 1.18
GAP = 0.06

# ---------------- column 1
y = TOP
y = header(C1, y, 'The question')
y = para_block(C1, y, [
    [('Trading strategies built on candlestick patterns, moving averages and momentum are promoted on YouTube and social media with hand-picked trades that worked. They are rarely shown across ', ''), ('every', 'i'), (' situation in which they would have fired, after costs.', '')],
    [('Do these strategies contain real predictive information, and can machine learning improve them without overfitting?', 'b')],
]) + GAP
y = header(C1, y, 'The strategy')
y = para_block(C1, y, [[('A popular small-cap ', ''), ('momentum pullback', 'i'), (' (Ross Cameron): stocks priced $3–$20, up ≥30% on the day, ≥5× normal volume, float under 10M shares. Buy when a shallow pullback resumes upward:', '')]])
y = para_block(C1, y, [
    [('pullback retraces ≤50% of the move', '')],
    [('price holds above VWAP and the 9 EMA, no topping tails', '')],
    [('stop at the pullback low, target at 2× the risk (2R)', '')],
], bullet='•', gap=0.0) + GAP + 0.04

# key findings box
bx, bw = C1
box_top = y
findings = [
    [('−0.32R', 'b'), (' per trade on development data after costs (263 trades, t = −3.5)', '')],
    [('≈0.3R', 'b'), (' per trade lost to costs, more than any gross edge measured', '')],
    [('+0.76R', 'b'), (' for the best of 120 optimizer trials on development data, then ', ''), ('−0.48R', 'b'), (' on the lockbox (Reality Check p = 0.20)', '')],
    [('−0.17R vs. −0.37R', 'b'), (': the ML filter halves the loss of the signals it sees, but still loses (p = 0.064 vs. random picks)', '')],
    [('0 of 8', 'b'), (' lockbox strategies earn returns significantly above zero', '')],
]
inner = (bx + 0.12, bw - 0.24)
lines = sum(est_lines(''.join(t for t, _ in f), BS, inner[1], 0.1) for f in findings)
box_h = 0.08 + 0.26 + lines * BS * LINE / 72 + 0.03 * len(findings) - 0.08
rect = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(bx), Inches(box_top), Inches(bw), Inches(box_h))
rect.fill.solid(); rect.fill.fore_color.rgb = NAVY; rect.line.fill.background()
tb, tf = textbox(inner[0], box_top + 0.07, inner[1], 0.24)
run(tf.paragraphs[0], 'KEY FINDINGS', size=10, bold=True, color=RGBColor(255, 255, 255), font=HEAD)
para_block(inner, box_top + 0.34, findings, color=RGBColor(255, 255, 255), bullet='>', bullet_color=RGBColor(255, 255, 255))
y = box_top + box_h + GAP + 0.02

y = header(C1, y, 'Testing honestly')
y = para_block(C1, y, [
    [('Costs:', 'b'), (' each fill slips max(10 bps, 2¢); each trade risks 1% of equity', '')],
    [('Development (DEV):', 'b'), (' Jan 1 – Aug 31, 2026, used for every choice', '')],
    [('Lockbox:', 'b'), (' Sep 1 – Nov 12, 2026, opened ', ''), ('once', 'i'), (' after everything was frozen', '')],
    [('Walk-forward', 'b'), (' training and testing; no shuffled cross-validation', '')],
    [("White's Reality Check", 'b'), (' over every variant tried, including failures', '')],
], bullet='•', gap=0.01) + GAP
y = header(C1, y, 'What moved the results')
y = para_block(C1, y, [[('Varying one setting at a time on DEV, most rule thresholds barely matter. Only ', ''), ('signal time', 'b'), (' and ', ''), ('minimum stop distance', 'b'), (' move the mean close to zero, and neither makes it clearly positive:', '')]]) + 0.03
y = picture(C1, y, 'sensitivity.png', width=2.95)
print('col1 end', round(y, 2))

# ---------------- column 2
y = TOP
y = header(C2, y, 'The platform')
y = para_block(C2, y, [[('Signal or Noise', 'i'), (' is a web app (Flask + React, about 10,000 lines) to chart data, build strategies from composable rules, and backtest them. A ', ''), ('point-in-time scanner', 'b'), (' re-checks the screening criteria on every 5-minute bar of about 12,000 listed and delisted stocks, using only data available at that bar and correcting for reverse splits.', '')]]) + 0.05
y = picture(C2, y, 'chart.png') + 0.03
y = caption(C2, y, "A backtest trade in the chart view: entry at the break of a signal candle's high, exit at the 3:1 target (+35%).") + GAP
y = header(C2, y, 'Machine learning: meta-labeling')
y = para_block(C2, y, [[('A looser version of the strategy produced ', ''), ('3,591 signals', 'b'), (' on DEV. For each, 37 features (candle shape, momentum, distance from VWAP and EMAs, volume, scanner state) predict whether the trade makes money after costs. The model only decides ', ''), ('which', 'i'), (' signals to take.', '')]])
y = para_block(C2, y, [
    [('Logistic regression, XGBoost and a random forest, 5 walk-forward folds', '')],
    [('Mean AUC 0.52–0.53: barely above chance', '')],
    [('Random forest, top 20% of signals: −0.09R vs. −0.25R for random picks of the same size (p = 0.013)', '')],
], bullet='•', gap=0.01) + GAP + 0.04
y = charttitle(C2, y, 'Every score decile loses money')
y = picture(C2, y, 'ml_deciles.png') + 0.03
y = caption(C2, y, 'Mean R per signal by random-forest score decile. The model separates bad signals from very bad ones.')
print('col2 end', round(y, 2))

# ---------------- column 3
y = TOP
y = charttitle(C3, y, 'The lockbox: Sep 1 – Nov 12, 2026')
y = picture(C3, y, 'lockbox_equity.png') + 0.05
rows = [('Strategy', 'Trades', 'Mean R', 'Return'),
        ('Base, no costs', '62', '+0.16', '+2.2%'),
        ('Base, with costs', '62', '−0.13', '−5.5%'),
        ('Optimized on DEV', '12', '−0.48', '−5.7%'),
        ('Best exploration candidates', '32 / 11', '+0.09 / +0.10', '+1.1 / +1.0%'),
        ('Promoted exploration variant', '8', '−0.52', '−3.9%'),
        ('Primary, all signals', '449', '−0.36', '−63.2%'),
        ('Primary + ML filter', '61', '−0.17', '−4.5%'),
        ('SPY buy and hold', '–', '–', '−1.3%')]
rh = 0.118
x, w = C3
tbl = s.shapes.add_table(len(rows), 4, Inches(x), Inches(y), Inches(w), Inches(rh * len(rows))).table
widths = [1.42, 0.5, 0.65, 0.55]
for i, cw in enumerate(widths):
    tbl.columns[i].width = Inches(cw)
tblPr = tbl._tbl.tblPr
for attr in ('firstRow', 'bandRow'):
    tblPr.set(attr, '0')
style = tblPr.find('{http://schemas.openxmlformats.org/drawingml/2006/main}tableStyleId')
for r_i, row in enumerate(rows):
    tbl.rows[r_i].height = Inches(rh)
    for c_i, val in enumerate(row):
        cell = tbl.cell(r_i, c_i)
        cell.fill.solid()
        cell.fill.fore_color.rgb = NAVY if r_i == 0 else (RGBColor(0xEE, 0xF1, 0xF6) if r_i % 2 == 0 else RGBColor(255, 255, 255))
        cell.margin_left = cell.margin_right = Inches(0.03)
        cell.margin_top = cell.margin_bottom = Inches(0.0)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT if c_i == 0 else PP_ALIGN.RIGHT
        run(p, val, size=SS, bold=(r_i == 0), color=RGBColor(255, 255, 255) if r_i == 0 else INK)
y += rh * len(rows) + 0.04
y = caption(C3, y, "All rows except the first include costs. Every positive result depends on its three best trades; no strategy's 95% confidence interval lies above zero.") + GAP
y = header(C3, y, 'Parameter search')
y = para_block(C3, y, [[('14 parameters searched by Bayesian (TPE) and random search, each tested on the following unseen month. Out of sample: TPE −0.04R, random search +0.19R per trade; both confidence intervals include zero.', '')]]) + 0.03
y = picture(C3, y, 'walkforward.png', width=2.95) + GAP
y = header(C3, y, 'Conclusions')
y = para_block(C3, y, [
    [('No detectable edge', 'b'), (' for this strategy on these stocks with retail costs. With 62 lockbox trades, an edge of +0.2R would need about 210 trades to detect: “could not detect” is not “does not exist”.', '')],
    [('Costs decide the sign.', 'b'), (' Promotional trades shown without costs describe a different strategy from the one a retail trader can execute.', '')],
    [('Search manufactures edges.', 'b'), (' The best development configurations did worst per trade on the lockbox. Without a lockbox and a multiple-testing correction, this project would have reported a profitable strategy.', '')],
    [('ML helps at the margin:', 'b'), (' it avoids the worst signals but cannot overcome costs.', '')],
], bullet='•', gap=0.03)
print('col3 end', round(y, 2))

for el in s.shapes._spTree.iter():
    tag = el.tag.split('}')[-1]
    if tag in ('latin', 'ea', 'cs', 'sym') and el.getparent().tag.endswith('rPr'):
        el.set('typeface', 'Arial')
for el in s.shapes._spTree.iter():
    if el.tag.split('}')[-1] in ('rPr', 'defRPr', 'endParaRPr') and el.find('{http://schemas.openxmlformats.org/drawingml/2006/main}latin') is None:
        from lxml import etree
        l = etree.SubElement(el, '{http://schemas.openxmlformats.org/drawingml/2006/main}latin'); l.set('typeface', 'Arial')
import os
os.makedirs(os.path.dirname(OUT), exist_ok=True)
prs.save(OUT)
print('saved')
