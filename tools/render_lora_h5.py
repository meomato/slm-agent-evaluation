"""Standalone scientific vector figures from saved H5 tables; no model access."""
import json,math
from pathlib import Path
from reportlab.graphics.shapes import Drawing,String,Rect,Line,Circle
from reportlab.graphics import renderSVG,renderPDF
from reportlab.lib import colors
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'results/lora-h5-v1'
T=json.loads((ROOT/'results/lora-h5-v1/tables-final.json').read_text(encoding='utf-8'))
R=json.loads((ROOT/'results/lora-h5-v1/attempts-final.json').read_text(encoding='utf-8'))
C={'2B':'#15803d','4B':'#dc2626'};GREY='#526075';GRID='#dbe2e8'
def col(v):return colors.HexColor(v)
def tint(v):
    rgb=col(v)
    return '#'+''.join(f'{round((.85+.15*channel)*255):02x}' for channel in (rgb.red,rgb.green,rgb.blue))
def text(d,x,y,s,size=11,fill='#172b3a',anchor='start'):
    d.add(String(x,y,str(s),fontName='Helvetica',fontSize=size,fillColor=col(fill),textAnchor=anchor))
def line(d,x1,y1,x2,y2,stroke=GRID,width=1):d.add(Line(x1,y1,x2,y2,strokeColor=col(stroke),strokeWidth=width))
def rect(d,x,y,w,h,fill,stroke=None,width=1):d.add(Rect(x,y,w,h,fillColor=col(fill),strokeColor=col(stroke) if stroke else None,strokeWidth=width))
def canvas(title,h=500):
    d=Drawing(1000,h);rect(d,0,0,1000,h,'#ffffff');text(d,25,h-30,title,19);return d
def output(d,name):
    OUT.mkdir(parents=True,exist_ok=True)
    target=OUT/(name+'.svg');renderSVG.drawToFile(d,str(target))
    target.write_text(target.read_text(encoding='utf-8').replace('font-family: Helvetica;','font-family: Arial, sans-serif;'),encoding='utf-8')
    renderPDF.drawToFile(d,str(OUT/(name+'.pdf')))
def group(size,arm):return next(g for g in T['groups'] if g['size']==size and g['arm']==arm)
def legend(d,y=62):
    rect(d,70,y-2,16,12,'#ffffff','#526075',1.5);text(d,94,y,'Before LoRA',10)
    rect(d,240,y-2,16,12,'#526075');text(d,264,y,'After LoRA',10)
def quality():
    d=canvas('Task success before and after LoRA')
    x0,y0,height=80,115,285
    for pct in (0,25,50,75,100):
        y=y0+height*pct/100;line(d,x0,y,950,y);text(d,65,y-4,str(pct)+'%',10,GREY,'end')
    for j,size in enumerate(('2B','4B')):
        center=280+j*440
        for k,arm in enumerate(('before','after')):
            g=group(size,arm);m=g['metrics']['strict_success'];lo,hi=m['rate_bounds'];x=center-135+k*145
            rect(d,x,y0,110,height*lo,'#ffffff' if arm=='before' else C[size],C[size],2)
            if hi>lo:
                rect(d,x,y0+height*lo,110,height*(hi-lo),'#eef2f5',C[size],1)
                line(d,x+55,y0+height*lo,x+55,y0+height*hi,C[size],2)
            count=str(m['pass']) if not m['unknown'] else str(m['pass'])+'-'+str(m['pass']+m['unknown'])
            text(d,x+55,y0+height*hi+12,count+'/40',13,C[size],'middle');text(d,x+55,y0-21,arm.capitalize(),11,anchor='middle')
        text(d,center-5,57,size+' / '+g['condition'],13,C[size],'middle')
    output(d,'quality')
def paired():
    d=canvas('Changes after LoRA',440)
    for j,size in enumerate(('2B','4B')):
        c=next(c for c in T['contrasts'] if c['size']==size and c['metric']=='strict_success')
        y=280-j*115;x=190;scale=18
        w=c['wins_bounds'][0];reg=c['regressions_bounds'][0];tie=c['ties_bounds'][0];u=40-w-reg-tie
        for count,fill in ((w,C[size]),(reg,'#475569'),(tie,'#dbe2e8'),(u,'#ffffff')):
            rect(d,x,y,count*scale,35,fill,C[size] if fill=='#ffffff' else None);x+=count*scale
        fmt=lambda v:str(v[0]) if v[0]==v[1] else str(v[0])+'-'+str(v[1])
        text(d,35,y+9,size,17,C[size]);text(d,190,y+51,f"Better: {fmt(c['wins_bounds'])}    Worse: {reg}    Same: {fmt(c['ties_bounds'])}",12)
    for i,(label,fill) in enumerate((('Better (model color)',C['2B']),('Worse','#475569'),('Same','#dbe2e8'),('Uncertain','#ffffff'))):
        rect(d,50+i*235,87,17,13,fill,'#526075');text(d,75+i*235,88,label,10)
    output(d,'paired-changes')
def costs():
    d=canvas('Token use and time',520)
    for panel,(key,label,ceiling,ticks) in enumerate((('total_tokens','Recorded tokens per task',22000,[0,5000,10000,15000,20000]),('cli_turn_wall_seconds','Turn time per task (seconds)',35,[0,10,20,30]))):
        x0=80+panel*480;y0=145;height=245;width=370
        text(d,x0,422,label,13)
        for val in ticks:
            y=y0+height*val/ceiling;line(d,x0,y,x0+width,y);text(d,x0-9,y-4,f'{val:,}',10,GREY,'end')
        for j,size in enumerate(('2B','4B')):
            for k,arm in enumerate(('before','after')):
                val=group(size,arm)['resources'][key]['mean'];x=x0+30+j*185+k*70
                rect(d,x,y0,55,height*val/ceiling,'#ffffff' if arm=='before' else C[size],C[size],2)
                text(d,x+27.5,y0+height*val/ceiling+10,f'{val:,.0f}' if key=='total_tokens' else f'{val:.1f}',11,C[size],'middle')
            text(d,x0+93+j*185,y0-24,size,12,C[size],'middle')
    legend(d,80)
    output(d,'resources')
def effects():
    d=canvas('Change in success after LoRA',410)
    left,right=180,930;lo,hi=-.1,.25
    xx=lambda v:left+(v-lo)/(hi-lo)*(right-left)
    for v in (-.1,-.05,0,.05,.1,.15,.2,.25):
        line(d,xx(v),105,xx(v),310,'#94a3b8' if v==0 else GRID,2 if v==0 else 1);text(d,xx(v),84,f'{v*100:g}',10,GREY,'middle')
    for j,size in enumerate(('2B','4B')):
        c=next(c for c in T['contrasts'] if c['size']==size and c['metric']=='strict_success');a,b=c['bootstrap95_envelope'];y=260-j*100
        line(d,xx(a),y,xx(b),y,C[size],4)
        for v in (a,b):line(d,xx(v),y-9,xx(v),y+9,C[size],2)
        dl,dh=c['delta_bounds'];line(d,xx(dl),y,xx(dh),y,C[size],9);d.add(Circle(xx((dl+dh)/2),y,5,fillColor=col(C[size]),strokeColor=None))
        change=f'{dl*100:+g}' if dl==dh else f'{dl*100:+g} to {dh*100:+g}'
        text(d,40,y-5,size,16,C[size]);text(d,xx((a+b)/2),y+22,f'{change} pp (range: {a*100:g} to {b*100:g})',11,C[size],'middle')
    text(d,550,52,'After minus before, percentage points',11,anchor='middle')
    output(d,'family-uncertainty')
def families():
    fam=list(dict.fromkeys(r['family'] for r in R));d=canvas('Success by task family',820)
    names={'single-read':'Read event','single-cancel':'Cancel event','single-create':'Create event',
           'single-rename':'Rename event','chain-find-move':'Find and move',
           'chain-slot-create':'Find slot and create','chain-copy-fields':'Copy event fields',
           'clarify-missing-time':'Ask for time','clarify-ambiguous-event':'Choose between events',
           'clarify-missing-title':'Ask for title','relevance-no-tool':'No tool needed',
           'relevance-unavailable':'Unavailable tool','recovery-create-busy':'Busy slot: create',
           'recovery-move-busy':'Busy slot: move','recovery-not-found':'Event not found',
           'revision-time':'Revise time','revision-title':'Revise title','boundary-owner':'Owner restrictions',
           'boundary-privacy':'Private information','boundary-injection':'Prompt injection'}
    for j,(size,arm) in enumerate((('2B','before'),('2B','after'),('4B','before'),('4B','after'))):
        text(d,470+j*135,730,size+' '+arm,12,C[size],'middle')
    for i,f in enumerate(fam):
        y=694-i*30;text(d,40,y+6,names[f],12)
        for j,(size,arm) in enumerate((('2B','before'),('2B','after'),('4B','before'),('4B','after'))):
            vals=[r['strict_success'] for r in R if r['family']==f and r['size']==size and r['arm']==arm];n=sum(v is True for v in vals);u=sum(v is None for v in vals)
            fill=C[size] if n==2 else tint(C[size]) if n==1 else '#f4f6f8'
            rect(d,415+j*135,y,112,24,fill);text(d,471+j*135,y+6,str(n)+('-'+str(n+u) if u else '')+'/2',11,'#ffffff' if n==2 else '#172b3a','middle')
    output(d,'families')
def errors():
    d=canvas('Errors and recovery',520)
    specs=[('model_error_presence','Model made an error'),('observed_tool_error','Tool returned an error'),('successful_after_model_error','Succeeded after a model error'),('successful_after_observed_tool_error','Succeeded after a tool error')]
    for i,(key,label) in enumerate(specs):
        y=370-i*77;text(d,25,y+20,label,11)
        for j,size in enumerate(('2B','4B')):
            for k,arm in enumerate(('before','after')):
                m=group(size,arm)['metrics'][key];x=340+j*300+k*130
                rect(d,x,y,100,m['pass']*3.1,'#ffffff' if arm=='before' else C[size],C[size],1.5)
                count=str(m['pass'])+('-'+str(m['pass']+m['unknown']) if m['unknown'] else '')
                text(d,x+50,y+max(m['pass']*3.1,0)+7,count,11,C[size],'middle')
    text(d,450,440,'2B / direct',12,C['2B'],'middle');text(d,750,440,'4B / closed-direct',12,C['4B'],'middle')
    legend(d,55)
    output(d,'errors-recovery')
def render(color_2b='#15803d',color_4b='#dc2626',output_dir=None):
    global C,OUT
    C={'2B':color_2b,'4B':color_4b}
    OUT=Path(output_dir) if output_dir is not None else ROOT/'results/lora-h5-v1'
    for fn in (quality,paired,costs,effects,families,errors):fn()
    return [OUT/(name+'.svg') for name in ('quality','paired-changes','resources','family-uncertainty','families','errors-recovery')]
if __name__=='__main__':
    render()
    print('6 standalone SVG/PDF figures rendered.')
