# 인간지표 알림: 이전 live.json과 새 live.json을 비교해 기준선을 새로 넘은 신호만 출력한다(객관값 기준).
import json,sys
from datetime import date
# 선택: 세 번째 인자 = 인간지표 기록 JSON([{"d":"YYYY-MM-DD","st":고점권 점수,"base":보통 날 건수}, ...]). 없으면 같이 꺾임은 보지 않는다.
REC=[];HTH=78
try:
    if len(sys.argv)>3:
        for r in json.load(open(sys.argv[3])):
            if isinstance(r,dict) and isinstance(r.get('st'),(int,float)) and isinstance(r.get('d'),str): REC.append({'d':r['d'][:10],'st':float(r['st'])});HTH={0.2:13,0.5:30,1:53,2:78,3:88}.get(r.get('base'),HTH)
except Exception: REC=[]
def load(p):
    try: return json.load(open(p))
    except Exception: return None
def sig(v):
    if not v or not v.get('peak'): return None
    p=v['peak'];c=p.get('comp') or {};dd=v.get('dd')
    q=None
    ex={e.get('k') for e in (p.get('excl') or [])}
    try:
        xs=[c.get('kvol'),None if 'frc' in ex else c.get('frc'),c.get('crl'),min(v['lev_rel'],v['inv_rel'])]
        xs=[x for x in xs if x is not None]
        q=sum(xs)/len(xs) if len(xs)>=3 else None
    except Exception: pass
    turn=False
    ph=p.get('ph') or {}
    try:
        cc=ph['c'];ks=[k for k in ['kvol','vix','scr','sck','frc','crl'] if k not in ex];m=len(ph['d'])
        sbs=[]
        for i in range(m):
            xs=[cc[k][i] for k in ks if cc.get(k) and cc[k][i] is not None]
            sbs.append(sum(xs)/len(xs) if len(xs)>=len(ks)-2 else None)
        last=[x for x in sbs[-10:] if x is not None];cur=sbs[-1]
        turn=bool(last) and cur is not None and max(last)>=80 and cur<=max(last)-3 and cur>=65 and dd is not None and dd<=-10
    except Exception: pass
    # 꺾임: 객관 단기 급락 위험 값과 인간지표를 반영한 값이 둘 다 70 이상이면서
    # 각자 최근 3일 최고에서 2점 이상 내려오기 시작한 날(첫날만). 최고가 −2% 이내, 인간지표 기록(REC)이 오늘 포함 3일 안에 있을 때만.
    # 반영 식은 계기판의 hMix(단기 하락 쪽)와 같다. 기록이 없는 날은 객관값 그대로.
    fold=False;qt=None;hm=None
    try:
        cc=ph['c'];ds=ph['d'];m=len(ds)
        def qtat(i):
            xs=[cc['scr'][i-1],cc['sck'][i-1],cc['kvol'][i],cc['vix'][i]]
            return None if any(x is None for x in xs) else sum(xs)/4
        def h3(day):
            t=date.fromisoformat(day);xs=[r['st'] for r in REC if 0<=(t-date.fromisoformat(r['d'])).days<=2]
            return sum(xs)/len(xs) if xs else None
        def mixed(i):
            x,h=qtat(i),h3(ds[i])
            if x is None or h is None: return x
            w=(5+(5 if (x<70 and x>=65) else 0))/100;mx=max(x,x*(1-w)+h*w)
            if h>=HTH and x<70 and x>=55: mx=max(mx,70)
            return mx
        def dn(f,i):
            v=f(i);pr=[f(i-1),f(i-2),f(i-3)]
            return v is not None and None not in pr and max(pr)>=70 and v>=70 and v<=max(pr)-2
        def ok(i): return h3(ds[i]) is not None and dn(qtat,i) and dn(mixed,i)
        if REC and m>=9 and dd is not None and dd>-2:
            hm=h3(ds[m-1]);qt=mixed(m-1)
            fold=bool(ok(m-1) and not ok(m-2))
    except Exception: pass
    return {'dd':dd,'q':q,'sb':p.get('sb'),'st':p.get('st'),'lb':p.get('lb'),'lt':p.get('lt'),'turn':turn,'fold':fold,'qt':qt,'hm':hm}
o=sig(load(sys.argv[1]));nw=sig(load(sys.argv[2]))
if not o or not nw: sys.exit(0)
ev=[]
def up(k,th,cond,msg):
    a,b=o.get(k),nw.get(k)
    if cond and b is not None and b>=th and (a is None or a<th): ev.append(msg.format(v=round(b)))
dd=nw['dd'] if nw['dd'] is not None else 0
if o['dd'] is not None and nw['dd'] is not None:
    if o['dd']>-10>=nw['dd']: ev.append(f'코스피가 고점 대비 {nw["dd"]}%로 하락장(−10%) 진입 → 상승 신호를 보기 시작')
    if o['dd']<=-10<nw['dd']: ev.append(f'코스피가 고점 대비 {nw["dd"]}%로 하락장 구간을 벗어남')
    if o['dd']<=-5<nw['dd']: ev.append(f'코스피가 고점 대비 {nw["dd"]}%로 고점 근처(−5% 이내) 진입 → 하락 위험 신호를 보기 시작')
up('q',65,dd<=-10,'단기 상승 신호 {v} — 기준선 65 넘음 (주식 비중 가이드 75%)')
up('sb',70,dd<=-10,'중기 상승 신호 {v} — 기준선 70 넘음, 1차 분할매수 검토 구간 (가이드 75%)')
if nw['turn'] and not o['turn']: ev.append('공포 정점 통과(2단계) — 중기 상승 신호가 80 이상 찍고 꺾임 (가이드 75%)')
up('lb',65,dd<=-10,'장기 상승 전환 신호 {v} — 기준선 65 넘음 (가이드 75%)')
if nw.get('fold') and not o.get('fold'): ev.append(f"🔻 꺾임 — 단기 급락 위험 신호가 객관 값과 인간지표 반영 값({round(nw['qt'])}, 인간지표 최근 3일 평균 {round(nw['hm'])}) 둘 다 기준선 70 위에서 내려오기 시작. 최고가 −2% 이내에서 이 모양은 시나리오 기준 과거 8번 중 6번이 10거래일 안에 −5% 이상 하락(평소 10%). 지금 고점 대비 {nw['dd']}%. 떠도 며칠 더 오른 뒤 빠진 경우가 많음. 실제 기록으로는 검증 전인 참고 신호")
up('st',55,dd>-5,'중기 하락 위험 신호 {v} — 55 넘음, 고점 경계 (가이드 50%)')
up('st',65,dd>-5,'중기 하락 위험 신호 {v} — 기준선 65 넘음 (가이드 40%)')
up('lt',60,dd>-7,'장기 하락 위험 신호 {v} — 기준선 60 넘음 (가이드 30%)')
# 장중 알림(ia): 새로 생기거나 상태가 바뀌면(장중 → 마감 확정/해제) 알린다
def ia(v):
    x=(v or {}).get('ia')
    return x if isinstance(x,dict) and x.get('d') and x.get('k') in ('top','bottom') else None
ia_o,ia_n=ia(load(sys.argv[1])),ia(load(sys.argv[2]))
if ia_n and (not ia_o or ia_o.get('d')!=ia_n.get('d') or ia_o.get('s')!=ia_n.get('s') or (ia_n.get('lvl') or 1)>(ia_o.get('lvl') or 1)):
    pc=lambda x:('+' if x>0 else '')+f'{x:.1f}%'
    try:
        if ia_n['k']=='top':
            lv2=(ia_n.get('lvl') or 1)>=2
            if ia_n.get('slow'):
                h={'live':'🔴⚡ 2차 꺾임 경고 (장중, 종가 확인 필요)','confirmed':'🔴⚡ 2차 꺾임 확정 — 종가도 경보 신고가 대비 −2% 아래','cleared':'2차 꺾임 경고 해제 — 회복하고 마감'}.get(ia_n['s'],'🔴⚡ 2차 꺾임 경고')
                ev.append(f"{h}: 하락 위험 신호가 켜진 신고가({ia_n.get('hd')}, {ia_n['ref']:,.0f}) 뒤 {ia_n.get('n')}거래일째 장중 {pc(ia_n['lo'])}, 지금 {pc(ia_n['now'])}. {ia_n.get('stat','')}")
                raise StopIteration
            h={'live':('⚡⚡ 장중 꺾임 경고 (−2%, 종가 확인 필요)' if lv2 else '⚡ 장중 꺾임 주의 (−1%, 종가 확인 필요)'),'confirmed':'⚡ 꺾임 확정 — 종가도 신고가 대비 −1% 아래','cleared':'장중 꺾임 '+('경고' if lv2 else '주의')+' 해제 — 회복하고 마감'}.get(ia_n['s'],'장중 꺾임 주의')
            ev.append(f"{h}: 하락 위험 신호가 켜진 신고가({ia_n['ref']:,.0f}) 다음 날 장중 {pc(ia_n['lo'])}, 지금 {pc(ia_n['now'])}. {ia_n.get('stat','')}")
        else:
            ev.append(f"⚡ 장중 투매: 단기 상승 신호 {ia_n.get('q')}인 하락장에서 장중 전날 대비 {pc(ia_n['lo'])}, 지금 {pc(ia_n['now'])}. {ia_n.get('stat','')}")
    except StopIteration: pass
    except Exception: pass
for e in ev: print(e)
