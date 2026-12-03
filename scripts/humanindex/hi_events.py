# 인간지표 알림: 이전 live.json과 새 live.json을 비교해 기준선을 새로 넘은 신호만 출력한다(객관값 기준).
import json,sys
def load(p):
    try: return json.load(open(p))
    except Exception: return None
def sig(v):
    if not v or not v.get('peak'): return None
    p=v['peak'];c=p.get('comp') or {};dd=v.get('dd')
    q=None
    try: q=(c['kvol']+c['frc']+c['crl']+min(v['lev_rel'],v['inv_rel']))/4
    except Exception: pass
    turn=False
    ph=p.get('ph') or {}
    try:
        cc=ph['c'];ks=['kvol','vix','scr','sck','frc','crl'];m=len(ph['d'])
        sbs=[]
        for i in range(m):
            xs=[cc[k][i] for k in ks if cc.get(k) and cc[k][i] is not None]
            sbs.append(sum(xs)/len(xs) if len(xs)>=4 else None)
        last=[x for x in sbs[-10:] if x is not None];cur=sbs[-1]
        turn=bool(last) and cur is not None and max(last)>=80 and cur<=max(last)-3 and cur>=65 and dd is not None and dd<=-10
    except Exception: pass
    return {'dd':dd,'q':q,'sb':p.get('sb'),'st':p.get('st'),'lb':p.get('lb'),'lt':p.get('lt'),'turn':turn}
o=sig(load(sys.argv[1]));nw=sig(load(sys.argv[2]))
if not o or not nw: sys.exit(0)
ev=[]
def up(k,th,cond,msg):
    a,b=o.get(k),nw.get(k)
    if cond and b is not None and b>=th and (a is None or a<th): ev.append(msg.format(v=round(b)))
dd=nw['dd'] if nw['dd'] is not None else 0
if o['dd'] is not None and nw['dd'] is not None:
    if o['dd']>-10>=nw['dd']: ev.append(f'코스피가 고점 대비 {nw["dd"]}%로 하락장(−10%) 진입 → 바닥 신호를 보기 시작')
    if o['dd']<=-10<nw['dd']: ev.append(f'코스피가 고점 대비 {nw["dd"]}%로 하락장 구간을 벗어남')
    if o['dd']<=-5<nw['dd']: ev.append(f'코스피가 고점 대비 {nw["dd"]}%로 고점 근처(−5% 이내) 진입 → 꼭지 경보를 보기 시작')
up('q',65,dd<=-10,'단기 반등 신호 {v} — 기준선 65 넘음 (주식 비중 가이드 75%)')
up('sb',70,dd<=-10,'중기 바닥 신호 {v} — 기준선 70 넘음, 1차 분할매수 검토 구간 (가이드 75%)')
if nw['turn'] and not o['turn']: ev.append('공포 정점 통과(2단계) — 중기 바닥 신호가 80 이상 찍고 꺾임 (가이드 75%)')
up('lb',65,dd<=-10,'장기 바닥 전환 신호 {v} — 기준선 65 넘음 (가이드 75%)')
up('st',55,dd>-5,'중기 꼭지 {v} — 55 넘음, 고점 경계 (가이드 50%)')
up('st',65,dd>-5,'중기 꼭지 경보 {v} — 기준선 65 넘음 (가이드 40%)')
up('lt',60,dd>-7,'장기 꼭지 경보 {v} — 기준선 60 넘음 (가이드 30%)')
for e in ev: print(e)
