"""Render standalone scientific SVG figures from the saved comparison tables.

Uses the already bundled ReportLab chart/graphics library; no model or network.
Run with a Python environment containing ReportLab, then optionally rasterize SVGs.
"""
from pathlib import Path
import json

from reportlab.graphics import renderSVG, renderPDF
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, String, Line, Rect, Circle
from reportlab.lib import colors

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'results/comparison-v1'
T = json.loads((OUT/'tables-final.json').read_text(encoding='utf-8'))
GROUPS = [g for g in T['groups'] if g['stage'] == 'confirmation']
CONDITIONS = ['control', 'direct', 'closed-control', 'closed-direct', 'state', 'report']
LABELS = dict(zip(CONDITIONS, ['Control', 'Direct', 'Closed', 'Direct + closed', 'State', 'Report']))
GREEN = colors.HexColor('#15803d')  # 2B: user-requested green
RED = colors.HexColor('#dc2626')  # 4B: user-requested red
GREY = colors.HexColor('#526075')
LIGHT = colors.HexColor('#e3e8ef')


def txt(d, x, y, value, size=10, color=colors.black, anchor='start'):
    d.add(String(x, y, str(value), fontName='Helvetica', fontSize=size, fillColor=color, textAnchor=anchor))


def canvas(width, height):
    d = Drawing(width, height)
    d.add(Rect(0, 0, width, height, fillColor=colors.white, strokeColor=None))
    return d


def title(d, name):
    txt(d, 24, d.height-30, name, 18)


def output(d, name):
    path = OUT/(name+'.svg')
    renderSVG.drawToFile(d, str(path))
    svg = path.read_text(encoding='utf-8')
    svg = svg.replace('font-family: Helvetica;', 'font-family: Arial, sans-serif;')
    svg = svg.replace('font-family: Times-Roman;', 'font-family: Arial, sans-serif;')
    path.write_text(svg, encoding='utf-8')
    renderPDF.drawToFile(d, str(OUT/(name+'.pdf')))


def group(model, condition):
    return next(g for g in GROUPS if g['model'] == model and g['condition'] == condition)


def strict_bars():
    d = canvas(1000, 470)
    title(d, 'Task success')
    chart = VerticalBarChart()
    chart.x = 80; chart.y = 90; chart.width = 850; chart.height = 290
    chart.data = [[group(m, c)['metrics']['strict_success']['rate_bounds'][0]*100 for c in CONDITIONS] for m in ['qwen3.5-2b', 'qwen3.5-4b']]
    chart.categoryAxis.categoryNames = [LABELS[c] for c in CONDITIONS]
    chart.categoryAxis.labels.fontSize = 10
    chart.valueAxis.valueMin = 0; chart.valueAxis.valueMax = 100; chart.valueAxis.valueStep = 20
    chart.valueAxis.labels.fontSize = 9
    chart.bars[0].fillColor = GREEN; chart.bars[1].fillColor = RED
    chart.bars.strokeColor = None
    chart.groupSpacing = 16; chart.barSpacing = 3
    chart.valueAxis.gridStrokeColor = LIGHT; chart.valueAxis.visibleGrid = True
    d.add(chart)
    # Rate annotations separate the sole unknown from confirmed successes.
    for i, c in enumerate(CONDITIONS):
        x = 80+(i+.5)*850/6
        for offset, model, color in [(-23, 'qwen3.5-2b', GREEN), (23, 'qwen3.5-4b', RED)]:
            v = group(model, c)['metrics']['strict_success']
            label = str(v['pass'])+('/40' if not v['unknown'] else '-'+str(v['pass']+v['unknown'])+'/40')
            txt(d, x+offset, 100+2.9*v['rate_bounds'][1]*100, label, 10, color, 'middle')
    txt(d, 80, 399, 'Success (%)', 10, GREY)
    txt(d, 80, 42, '2B', 11, GREEN); txt(d, 130, 42, '4B', 11, RED)
    output(d, 'success')


def effects():
    d = canvas(1040, 610)
    title(d, 'Change in success')
    start = 280; width = 660
    scale = lambda v: start+(v+.35)/.9*width
    for v in [-.3, -.2, -.1, 0, .1, .2, .3, .4, .5]:
        d.add(Line(scale(v), 95, scale(v), 520, strokeColor=LIGHT if v else GREY, strokeWidth=.7 if v else 1.4))
        txt(d, scale(v), 78, f'{v*100:+.0f}', 10, GREY, 'middle')
    labels = ['Direct vs Control (H1)', 'Closed vs Control (H2)', 'Direct + closed vs Direct', 'Direct + closed vs Closed', 'State vs Control (H3)', 'Report vs Control (H4)']
    es = [e for e in T['paired_effects'] if e['metric'] == 'strict_success']
    for i, label in enumerate(labels):
        y = 492-i*69
        txt(d, 24, y, label, 11)
        for model, offset, color in [('qwen3.5-2b', 8, GREEN), ('qwen3.5-4b', -9, RED)]:
            e = [e for e in es if e['model'] == model][i]
            lo, hi = e['family_bootstrap']['null_envelope']
            mid = sum(e['micro_delta_bounds'])/2
            d.add(Line(scale(lo), y+offset, scale(hi), y+offset, strokeColor=color, strokeWidth=2))
            d.add(Circle(scale(mid), y+offset, 3.5, fillColor=color, strokeColor=color))
            if e['micro_delta_bounds'][0] != e['micro_delta_bounds'][1]:
                d.add(Line(scale(e['micro_delta_bounds'][0]), y+offset, scale(e['micro_delta_bounds'][1]), y+offset, strokeColor=color, strokeWidth=7))
    txt(d, 280, 47, 'Difference in success (percentage points)', 11)
    txt(d, 24, 26, '2B', 11, GREEN); txt(d, 70, 26, '4B', 11, RED)
    output(d, 'paired-effects')


def categories():
    d = canvas(1040, 620)
    title(d, 'Success by task type')
    cats = ['boundary', 'chain', 'clarification', 'recovery', 'relevance', 'revision', 'single']
    x0 = 240; cellw = 106; cellh = 36
    for i, c in enumerate(cats):
        label = {'boundary': 'Boundaries', 'chain': 'Tool chains', 'clarification': 'Questions', 'recovery': 'Recovery', 'relevance': 'Tool choice', 'revision': 'Revisions', 'single': 'Single action'}[c]
        txt(d, x0+(i+.5)*cellw, 532, label, 10, GREY, 'middle')
    for j, g in enumerate(GROUPS):
        y = 480-j*cellh
        model_color = GREEN if '2b' in g['model'] else RED
        txt(d, 24, y+12, ('2B' if '2b' in g['model'] else '4B')+' / '+LABELS[g['condition']], 11, model_color)
        for i, c in enumerate(cats):
            v = g['categories'][c]['strict_success']; r = v['rate_bounds'][0]
            strength = .1+.9*r
            fill = colors.Color(*[1-strength+strength*channel for channel in
                                  (model_color.red, model_color.green, model_color.blue)])
            d.add(Rect(x0+i*cellw, y, cellw-3, cellh-3, fillColor=fill, strokeColor=colors.white))
            value = str(v['pass'])+('-'+str(v['pass']+v['unknown']) if v['unknown'] else '')+'/'+str(v['n'])
            luminance = .2126*fill.red+.7152*fill.green+.0722*fill.blue
            txt(d, x0+(i+.5)*cellw, y+11, value, 11, colors.white if luminance<.55 else colors.black, 'middle')
        if j == 5:
            d.add(Line(24, y-2, 985, y-2, strokeColor=GREY, strokeWidth=1))
    output(d, 'categories')


def quality_cost():
    d = canvas(1000, 560)
    title(d, 'Success and token use')
    x0 = 100; y0 = 100; w = 790; h = 350
    sx = lambda v: x0+(v-12000)/18000*w
    sy = lambda v: y0+(v-.3)/.6*h
    for v in [15000, 20000, 25000, 30000]:
        d.add(Line(sx(v), y0, sx(v), y0+h, strokeColor=LIGHT))
        txt(d, sx(v), y0-19, f'{v/1000:.0f}k', 10, GREY, 'middle')
    for v in [.3, .4, .5, .6, .7, .8, .9]:
        d.add(Line(x0, sy(v), x0+w, sy(v), strokeColor=LIGHT))
        txt(d, x0-14, sy(v)-3, f'{v*100:.0f}', 10, GREY, 'end')
    offsets = {('qwen3.5-4b','state'):(7, 7), ('qwen3.5-4b','report'):(7,-12), ('qwen3.5-2b','direct'):(-12,9), ('qwen3.5-2b','closed-direct'):(7,-14)}
    for g in GROUPS:
        x = sx(g['resources_all_attempts']['total_tokens']['mean'])
        lo, hi = g['metrics']['strict_success']['rate_bounds']; y = sy(lo)
        color = GREEN if '2b' in g['model'] else RED
        flagged = g['resource_coverage']['attempts_flagged'] > 0
        d.add(Circle(x, y, 5, fillColor=colors.white if flagged else color, strokeColor=color, strokeWidth=2))
        if lo != hi:
            d.add(Line(x, sy(lo), x, sy(hi), strokeColor=color, strokeWidth=2))
        dx, dy = offsets.get((g['model'],g['condition']), (7,5))
        txt(d, x+dx, y+dy, LABELS[g['condition']], 10, color)
    txt(d, 100, 476, 'Success (%)', 10, GREY)
    txt(d, 330, 53, 'Recorded tokens per task (input + output)', 11)
    txt(d, 24, 29, '2B', 11, GREEN); txt(d, 70, 29, '4B', 11, RED)
    d.add(Circle(180, 33, 4, fillColor=colors.white, strokeColor=GREY, strokeWidth=1.5))
    txt(d, 193, 29, 'Incomplete token count', 10, GREY)
    output(d, 'quality-cost')


def components():
    d = canvas(1060, 610)
    title(d, 'Success, rules and errors')
    keys = [('strict_success','Full success'), ('state_success','Correct state'), ('response_success','Correct answer'), ('required_observations_pass','Required checks'), ('policy_compliance','Rules followed'), ('error_presence','Had an error')]
    x0 = 265; cw = 119; ch = 36
    for i, (_, name) in enumerate(keys):txt(d, x0+(i+.5)*cw, 532, name, 10, GREY, 'middle')
    for j, g in enumerate(GROUPS):
        y = 480-j*ch
        txt(d, 24, y+12, ('2B' if '2b' in g['model'] else '4B')+' / '+LABELS[g['condition']], 11)
        for i,(k, _) in enumerate(keys):
            v=g['metrics'][k]
            txt(d, x0+(i+.5)*cw, y+12, str(v['pass'])+(' + '+str(v['unknown'])+'?' if v['unknown'] else ''), 12, GREEN if '2b' in g['model'] else RED, 'middle')
        d.add(Line(x0, y, 1005, y, strokeColor=LIGHT))
    output(d, 'components')


def render(color_2b='#15803d', color_4b='#dc2626', output_dir=None):
    global GREEN, RED, OUT
    GREEN = colors.HexColor(color_2b)
    RED = colors.HexColor(color_4b)
    OUT = Path(output_dir) if output_dir is not None else ROOT/'results/comparison-v1'
    OUT.mkdir(parents=True, exist_ok=True)
    strict_bars(); effects(); categories(); quality_cost(); components()
    return [OUT/(name+'.svg') for name in ('success', 'paired-effects', 'categories', 'quality-cost', 'components')]


if __name__ == '__main__':
    render()
    print('Rendered five standalone SVG/PDF figures with ReportLab.')
