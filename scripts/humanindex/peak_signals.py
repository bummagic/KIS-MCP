"""인간지표 꼭지 경보·신호의 구성 지표 계산 (조회 전용).

live_short.py가 부른다. 반환값은 계기판이 쓰는 0~100 지표들의 "지금 값"과 "최근 20거래일 평균".
정의는 백테스트(인간지표-꼭지-예측-시험, 장기 추세전환 시험)와 같다.

  단기 하방 꼭지 신호 = 평균(코스피 변동성, VIX, 주식폭락 검색, 폭락확인 검색, 반대매매, 100 − 신용÷예탁금)
  단기 상방 꼭지 경보 = 평균(개인 순매수 20일, 하락 베팅 비중, 100 − 레버리지 열기)
  장기 하방 전환 신호 = 20일 평균의 평균(주식폭락 검색, 폭락확인 검색, 반대매매, 100 − 신용÷예탁금)
  장기 상방 꼭지 경보 = 20일 평균의 평균(하락 베팅 비중, 100 − 레버리지 열기, 개인 순매수 20일,
                                       100 − 물린사람 검색, 100 − 신용 13주 증가)

자료
  - 검색량: 네이버 데이터랩 검색어트렌드(NAVER API HUB). 비밀값 NAVER_CLIENT_ID / NAVER_CLIENT_SECRET.
  - 개인 순매수: 네이버 증권 시장별 투자자 동향(코스피+코스닥, 억 원). 이전 값은 태그의 flow.csv에 쌓는다.
  - 신용잔고·예탁금·반대매매: 금융투자협회 주간값을 저장소의 kofia_weekly.csv로 수동 갱신(GitHub에서 접속 불가).
"""
import io
import json
import os
import time
from datetime import timedelta

import numpy as np
import pandas as pd
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Mozilla/5.0"}
REPO_RAW = "https://raw.githubusercontent.com/bummagic/KIS-MCP/humanindex-live/flow.csv"

SEARCH = {
    "scr": ["주식 폭락", "증시 폭락", "코스피 폭락"],
    "sck": ["주식 폭락", "코스피 폭락", "증시 폭락", "서킷브레이커", "사이드카", "블랙먼데이", "주식 폭락 이유"],
    "stk": ["물타기", "물타기 계산기", "평단가 계산기", "주식 물렸을때", "주식 손실", "주식 반토막", "주식 본전", "주식 존버", "손절 타이밍", "주식 손절"],
    # 고점 걱정 검색(고점·조정): 신고가권 "강한 주의" 판정용. 판단 점수(sb·st·lb·lt)에는 넣지 않는다.
    "pkw": ["주식 고점", "코스피 고점", "증시 고점", "주식 꼭지", "고점 신호", "주식 조정", "증시 조정", "코스피 조정"],
}


def pct(s: pd.Series, n: int = 250, minp: int = 120) -> pd.Series:
    """직전 n개 안에서의 위치(0~100). 당일은 비교 대상에서 뺀다."""
    return s.rolling(n, min_periods=minp).apply(lambda x: (x[:-1] < x[-1]).mean(), raw=True) * 100


def search_series(today) -> pd.DataFrame:
    cid, sec = os.environ.get("NAVER_CLIENT_ID", "").strip(), os.environ.get("NAVER_CLIENT_SECRET", "").strip()
    if not cid or not sec:
        print("search: no NAVER secrets")
        return pd.DataFrame()
    body = {"startDate": (today - timedelta(days=760)).strftime("%Y-%m-%d"), "endDate": today.strftime("%Y-%m-%d"),
            "timeUnit": "date", "keywordGroups": [{"groupName": k, "keywords": v} for k, v in SEARCH.items()]}
    hdr = {"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": sec, "Content-Type": "application/json"}
    for i in range(3):
        try:
            r = requests.post("https://naverapihub.apigw.ntruss.com/search-trend/v1/search", headers=hdr, json=body, timeout=30)
            if r.status_code == 200:
                rows = [(g["title"], p["period"], p["ratio"]) for g in r.json().get("results", []) for p in g.get("data", [])]
                df = pd.DataFrame(rows, columns=["k", "date", "ratio"])
                df["date"] = pd.to_datetime(df.date)
                return df.pivot(index="date", columns="k", values="ratio").asfreq("D").fillna(0.0)
            print("search HTTP", r.status_code, r.text[:200])
            if r.status_code in (400, 401, 403):
                break
        except Exception as e:  # noqa: BLE001
            print("search error", type(e).__name__, str(e)[:150])
        time.sleep(2 + i)
    return pd.DataFrame()


def flow_series(trade_days) -> pd.Series:
    """개인 순매수(코스피+코스닥) 일별. 태그의 flow.csv → 없으면 저장소 seed. 빠진 날만 새로 받는다."""
    base = None
    try:
        r = requests.get(REPO_RAW + f"?t={int(time.time())}", timeout=20)
        if r.status_code == 200 and r.text.startswith("date"):
            base = pd.read_csv(io.StringIO(r.text))
    except Exception:  # noqa: BLE001
        base = None
    if base is None:
        base = pd.read_csv(os.path.join(HERE, "flow_seed.csv"))
    s = base.set_index("date")["individual"].astype(float)
    s.index = s.index.astype(int)
    have = set(s.index)
    need = [int(d.strftime("%Y%m%d")) for d in trade_days if int(d.strftime("%Y%m%d")) > max(have)]
    for d in need[-60:]:
        tot, ok = 0.0, True
        for mk in ("KOSPI", "KOSDAQ"):
            try:
                js = requests.get(f"https://m.stock.naver.com/api/index/{mk}/trend?bizdate={d}", headers=UA, timeout=15).json()
                if str(js.get("bizdate")) != str(d):
                    ok = False
                    break
                tot += float(str(js.get("personalValue")).replace(",", "").replace("+", ""))
            except Exception:  # noqa: BLE001
                ok = False
                break
        if ok:
            s.loc[d] = tot
        time.sleep(0.2)
    s = s.sort_index()
    os.makedirs("out", exist_ok=True)
    s.rename("individual").reset_index().rename(columns={"index": "date"}).to_csv("out/flow.csv", index=False)
    out = pd.Series(s.values, index=pd.to_datetime(s.index.astype(str)))
    return out



def load_excl() -> list:
    """일시적으로 왜곡된 재료와 기간(excl.json). 그 기간에는 그 재료를 빼고 나머지로 평균한다."""
    try:
        return json.load(open(os.path.join(HERE, "excl.json"), encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def apply_excl(df: pd.DataFrame, excl: list) -> pd.DataFrame:
    out = df.copy()
    for e in excl:
        k = e.get("k")
        if k in out.columns:
            m = (out.index >= pd.Timestamp(e["from"])) & (out.index <= pd.Timestamp(e["to"]))
            out.loc[m, k] = np.nan
    return out


def excl_now(excl: list, day) -> set:
    t = pd.Timestamp(day)
    return {e["k"] for e in excl if pd.Timestamp(e["from"]) <= t <= pd.Timestamp(e["to"])}

def kofia_frame() -> pd.DataFrame:
    """금융투자협회 값. 일별 백분위 파일(kofia_daily_pct.csv)이 있으면 그것을 쓰고, 공개가 하루 늦으므로 다음 영업일에 반영한다."""
    dp = os.path.join(HERE, "kofia_daily_pct.csv")
    if os.path.exists(dp):
        k = pd.read_csv(dp, parse_dates=["date"]).set_index("date").sort_index()
        w = pd.DataFrame(index=k.index + pd.offsets.BDay(1))
        w["forced_p"] = k.frc.values
        w["ratio_p"] = 100 - k.crl.values
        w["cg_p"] = 100 - k.cgs.values
        w.attrs["asof"] = k.index[-1].strftime("%Y-%m-%d")
        return w
    k = pd.read_csv(os.path.join(HERE, "kofia_weekly.csv"), parse_dates=["Date"]).set_index("Date").sort_index()
    w = pd.DataFrame(index=k.index)
    w["ratio_p"] = pct(k.credit / k.deposit, 52, 52)
    w["cg_p"] = pct(k.credit.pct_change(13), 52, 52)
    w["forced_p"] = pct(k.forced, 52, 52)
    w.attrs["asof"] = k.index[-1].strftime("%Y-%m-%d")
    return w


def alloc_guide(c: pd.DataFrame, m20: pd.DataFrame, d: pd.DataFrame) -> dict:
    """보유 비중 가이드(계기판과 같은 규칙, 객관값). 신호가 켜진 날부터 40거래일 유지, 그 뒤 신호 없으면 60%.
    하락장(고점 −10% 이하): 2단계·단기 반등 65·중기 바닥 70·장기 바닥 전환 65 중 하나 → 75%
    장기 꼭지 60 이상(고점 −7% 이내) → 30%, 중기 꼭지 65 이상(−5% 이내) → 40%, 55 이상 → 50%"""
    def mean(df, ks):
        x = df.reindex(columns=ks)
        return x.mean(axis=1, skipna=True).where(x.notna().sum(axis=1) > 0)
    sb = mean(c, ["kvol", "vix", "scr", "sck", "frc", "crl"])
    st = mean(c, ["ind", "shr", "lvc"])
    lb = mean(m20, ["scr", "sck", "frc", "crl"])
    lt = mean(m20, ["shr", "lvc", "ind", "stk", "cgs"])
    q = pd.concat([c["kvol"], c["frc"], c["crl"], np.minimum(d.lev_rel, d.inv_rel).reindex(c.index) * 100], axis=1).mean(axis=1, skipna=True)
    dd = d.dd * 100
    idx = c.index
    base, cur, why, since, until = 60, 60, "신호 없음(기본)", None, -1
    sbv = sb.values
    for i in range(len(idx)):
        r = None
        x = dd.iloc[i]
        if np.isfinite(x):
            if x <= -10:
                w10 = sbv[max(0, i - 9):i + 1]
                mx = np.nanmax(w10) if np.isfinite(w10).any() else np.nan
                turn = np.isfinite(mx) and mx >= 80 and np.isfinite(sbv[i]) and sbv[i] <= mx - 3 and sbv[i] >= 65
                if turn: r = (75, "공포 정점 통과(2단계)")
                elif np.isfinite(q.iloc[i]) and q.iloc[i] >= 65: r = (75, "단기 반등 신호 65 이상")
                elif np.isfinite(sbv[i]) and sbv[i] >= 70: r = (75, "중기 바닥 신호 70 이상")
                elif np.isfinite(lb.iloc[i]) and lb.iloc[i] >= 65: r = (75, "장기 바닥 전환 신호 65 이상")
            if r is None and x > -7 and np.isfinite(lt.iloc[i]) and lt.iloc[i] >= 60: r = (30, "장기 꼭지 경보 60 이상")
            if r is None and x > -5 and np.isfinite(st.iloc[i]):
                if st.iloc[i] >= 65: r = (40, "중기 꼭지 경보 65 이상")
                elif st.iloc[i] >= 55: r = (50, "중기 꼭지 55 이상(고점 경계)")
        if r and (i > until or abs(r[0] - base) >= abs(cur - base)):
            if r[0] != cur or i > until:
                since = idx[i]
            cur, why, until = r[0], r[1], i + 40
        elif i > until and cur != base:
            cur, why, since = base, "신호 없음(기본)", idx[i]
    return {"w": int(cur), "why": why, "since": since.strftime("%Y-%m-%d") if since is not None else None,
            "left": int(max(0, until - (len(idx) - 1)))}


def compute(d: pd.DataFrame, today) -> dict:
    """d: 한국 거래일 인덱스, 열 kvol·vix_p·share·lev_rel(0~1 백분위). 반환: 지표 지금 값·20일 평균, 점수, 출처 시점."""
    idx = d.index
    c = pd.DataFrame(index=idx)
    c["kvol"] = d.kvol * 100
    c["vix"] = d.vix_p * 100
    c["shr"] = d.share * 100
    c["lvc"] = 100 - d.lev_rel * 100
    src = {}
    sr = search_series(today)
    if len(sr):
        for k in SEARCH:
            if k in sr:
                p = pct(sr[k].rolling(28, min_periods=14).mean(), 365, 120)
                c[k] = p.reindex(idx.union(p.index)).ffill().reindex(idx)
        c["stk"] = 100 - c["stk"] if "stk" in c else np.nan
        src["search"] = sr.index[-1].strftime("%Y-%m-%d")
    fl = flow_series(idx)
    if len(fl):
        p = pct(fl.rolling(20).sum(), 250, 120)
        c["ind"] = p.reindex(idx.union(p.index)).ffill().reindex(idx)
        src["flow"] = fl.index[-1].strftime("%Y-%m-%d")
    kf = kofia_frame()
    kk = kf.reindex(idx.union(kf.index)).ffill().reindex(idx)
    c["frc"] = kk.forced_p
    c["crl"] = 100 - kk.ratio_p
    c["cgs"] = 100 - kk.cg_p
    src["kofia"] = kf.attrs["asof"]
    m20 = c.rolling(20, min_periods=10).mean()
    excl = load_excl()
    cs = apply_excl(c, excl)  # 신호 계산용(왜곡 기간 재료 제외)
    m20s = apply_excl(m20, excl)
    last, lastm = c.iloc[-1], m20.iloc[-1]
    lasts, lastms = cs.iloc[-1], m20s.iloc[-1]
    ex = excl_now(excl, idx[-1])

    def sc(row, keys):
        keys = [k for k in keys if k not in ex]
        v = [row.get(k) for k in keys]
        v = [x for x in v if x is not None and np.isfinite(x)]
        return round(float(np.mean(v)), 1) if len(v) == len(keys) else None

    rnd = lambda s: {k: (None if (v is None or not np.isfinite(v)) else round(float(v), 1)) for k, v in s.items()}
    # 최근 70거래일 지표 값(일별·20일 평균) — 계기판에서 어제·1주 전·1달 전 비교와 작은 추이 그래프에 씀
    tail = c.iloc[-125:]  # 가짜 바닥 점검이 저점 뒤 120거래일까지 보도록 넉넉히
    tailm = m20.iloc[-125:]
    col = lambda s: [None if (v is None or not np.isfinite(v)) else round(float(v), 1) for v in s.values]
    ph = {"d": [t.strftime("%Y-%m-%d") for t in tail.index],
          "c": {k: col(tail[k]) for k in tail.columns},
          "m": {k: col(tailm[k]) for k in tailm.columns}}
    alloc = None
    try:
        alloc = alloc_guide(cs, m20s, d)
    except Exception as e:  # noqa: BLE001
        print("alloc failed:", type(e).__name__, str(e)[:120])
    return {
        "ph": ph,
        "alloc": alloc,
        "comp": rnd(last), "comp20": rnd(lastm), "src": src,
        "sb": sc(lasts, ["kvol", "vix", "scr", "sck", "frc", "crl"]),
        "st": sc(lasts, ["ind", "shr", "lvc"]),
        "lb": sc(lastms, ["scr", "sck", "frc", "crl"]),
        "lt": sc(lastms, ["shr", "lvc", "ind", "stk", "cgs"]),
        "excl": [e for e in excl if e.get("k") in ex],
    }
