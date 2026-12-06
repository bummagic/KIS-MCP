"""인간지표 단기 눈금(10~20일) 계산. 조회 전용: 시세·거래량만 읽는다.

출력: out/short.json  (계기판이 읽는 값)
장중 알림(ia, ia_hist): 하락 위험 신호가 켜진 신고가 다음 날 장중 −1%, 상승 신호 65 이상 하락장의 장중 −3% 급락.
정의는 백테스트(인간지표-단기눈금-기간시험)와 같다.
  - 장세: 코스피 최근 250거래일 최고치 대비 하락폭(dd). −10% 이하면 하락장(phase=down), 아니면 상승·보합장(up)
    (2026-12-03 변경. 이전 정의 "250일 평균 아래 + 60일 수익률 마이너스"는 하락장의 상당 부분을 놓쳤음)
  - 레버리지 열기: KODEX 레버리지 거래대금 ÷ KODEX 200 거래대금, 5일 평균, 직전 249일 대비 백분위
  - 곱버스·인버스 열기: (인버스+곱버스) ÷ KODEX 200 거래대금, 5일 평균, 백분위 (레버리지와 조합으로 읽음)
  - 하락 베팅 비중: (인버스+곱버스) ÷ (인버스+곱버스+레버리지) 거래대금, 같은 방식
  - 코스피 변동성: 20일 일간수익률 표준편차의 백분위
  - 미국 하락 베팅 비중: SQQQ ÷ (SQQQ+TQQQ) 거래대금, 5일 평균, 백분위 (상승 국면 참고)
  - 나스닥100 1년 평균 대비·60일 수익률 (표시용, 계산에는 안 씀)
  - VIX: 종가의 백분위 / CNN 공포·탐욕: 100 − 지수 값 (둘 다 미국 전날 종가, 하루 늦춰 맞춤)
거래대금은 종가×거래량 근사. 장중에는 당일 값이 진행 중인 값이다.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd
import requests
import yfinance as yf

TICKERS = {"^KS11": "KOSPI", "^VIX": "VIX", "^NDX": "NDX", "SQQQ": "SQQQ", "TQQQ": "TQQQ", "069500.KS": "K200", "122630.KS": "LEV", "114800.KS": "INV", "252670.KS": "INV2X"}
KST = timezone(timedelta(hours=9))


def pct(s: pd.Series) -> pd.Series:
    return s.rolling(250).apply(lambda x: (x[:-1] < x[-1]).mean(), raw=True)


def fear_greed() -> pd.Series:
    """CNN 공포·탐욕 지수 일별 값. CNN 공개 그래프 자료 → 실패 시 공개 모음 CSV."""
    try:
        r = requests.get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
                         headers={"User-Agent": "Mozilla/5.0", "Referer": "https://edition.cnn.com/"}, timeout=20)
        r.raise_for_status()
        pts = r.json()["fear_and_greed_historical"]["data"]
        s = pd.Series({pd.to_datetime(p["x"], unit="ms").normalize(): float(p["y"]) for p in pts})
        if len(s) > 200:
            return s.sort_index()
    except Exception as e:  # noqa: BLE001
        print("cnn direct failed:", e)
    df = pd.read_csv("https://raw.githubusercontent.com/whit3rabbit/fear-greed-data/main/fear-greed.csv", parse_dates=["Date"])
    return df.set_index("Date")["Fear Greed"].astype(float).sort_index()


IA_TOP = "하락 위험 신호 중 장중 −1%: 과거 25번 중 16번(64%)이 10거래일 안에 신고가보다 5% 넘게 하락 (종가도 −1% 이하로 마감하면 12번 중 10번)"
IA_TOP2 = "하락 위험 신호 중 장중 −2%: 과거 11번 모두 10거래일 안에 신고가보다 5% 넘게 하락 (독립 사례 5번)"
IA_TOP2S = "2차 경고(경보 신고가 뒤 10거래일 안 장중 −2%): 과거 15번 중 9번(60%)이 20거래일 안에 5% 더 하락, 8번(53%)이 고점 대비 −10% 도달 (경보 없는 신고가에서 같은 하락은 0%)"
IA_BOT = "상승 신호 65 이상에서 장중 −3% 급락: 과거 32번 중 75%가 20일 뒤 상승, 중앙값 +7.6% (신호 없을 때 급락은 45%, −1.9%)"


def intraday_alerts(raw, d: pd.DataFrame, peak: dict, intraday: bool):
    """장중 알림 (백테스트: 인간지표-장중-알림-시험).
    - 꼭지: 1년 신고가(종가) 다음 날, 그 신고가일에 하락 위험 신호(불안 3일평균 ≥45 또는 10일 안 하락 위험 신호 ≥65 또는 고점 걱정 검색 ≥95·폭락 확인 검색 ≥60)가 있었고
      장중 저가가 신고가 종가보다 1% 이상 낮아짐(2% 이상이면 lvl 2). 장중=live, 마감 뒤 종가 −1% 이하=confirmed, 아니면 cleared.
    - 바닥: 고점 대비 −10% 이하, 단기 상승 신호(변동성·반대매매·빚 정리·투매 평균) ≥65, 장중 저가가 전날 종가보다 3% 이상 낮음.
    구간 밖의 장중 출렁임은 알리지 않는다(과거에 의미 없었음)."""
    ph = (peak or {}).get("ph")
    if not ph:
        return None, [], None
    pd_idx = pd.to_datetime(ph["d"])
    c = pd.DataFrame({k: pd.Series(v, index=pd_idx, dtype=float) for k, v in ph["c"].items()})

    def hl(sym, col):
        try:
            return raw[sym][col]
        except Exception:  # noqa: BLE001
            return pd.Series(dtype=float)
    kh, kl, kc = hl("^KS11", "High"), hl("^KS11", "Low"), hl("^KS11", "Close")
    zh, zl, zc = hl("069500.KS", "High"), hl("069500.KS", "Low"), hl("069500.KS", "Close")
    C = d.px.astype(float)
    H = kh.reindex(C.index).astype(float)
    L = kl.reindex(C.index).astype(float)
    # 코스피 고가·저가가 비면(야후 누락) KODEX 200 비율로 근사
    miss = L.isna() | H.isna() | kc.reindex(C.index).isna()
    zr = pd.DataFrame({"h": zh, "l": zl, "c": zc}).reindex(C.index)
    H = H.where(~miss, C * zr.h / zr.c)
    L = L.where(~miss, C * zr.l / zr.c)
    C250 = C.rolling(250, min_periods=60).max()
    F0 = c[["kvol", "vix", "scr", "shr"]].mean(axis=1, skipna=False) if all(k in c for k in ("kvol", "vix", "scr", "shr")) else pd.Series(np.nan, index=c.index)
    F = F0.rolling(3, min_periods=1).mean().where(F0.notna())
    st = c[["ind", "shr", "lvc"]].mean(axis=1, skipna=False) if all(k in c for k in ("ind", "shr", "lvc")) else pd.Series(np.nan, index=c.index)
    lv, iv = (d.lev_rel * 100).reindex(c.index), (d.inv_rel * 100).reindex(c.index)
    try:  # 왜곡 기간 재료(excl.json)는 빼고 나머지로 평균
        from peak_signals import load_excl, apply_excl
        cq = apply_excl(c, load_excl())
    except Exception:  # noqa: BLE001
        cq = c
    qparts = pd.concat([cq.get("kvol"), cq.get("frc"), cq.get("crl"), np.minimum(lv, iv)], axis=1) if all(k in c for k in ("kvol", "frc", "crl")) else None
    q = qparts.mean(axis=1, skipna=True).where(qparts.notna().sum(axis=1) >= 3) if qparts is not None else pd.Series(np.nan, index=c.index)
    pos = {t: i for i, t in enumerate(C.index)}
    fin = lambda x: x is not None and np.isfinite(x)
    ishigh = (C >= C250 * 0.9999) & C250.notna()

    def warned(ti):
        if ti not in c.index:
            return False, np.nan
        j = c.index.get_loc(ti)
        fh = F.iloc[j]
        sh = st.iloc[max(0, j - 10): j + 1].max()
        pk, sk = c.get("pkw", pd.Series(dtype=float)).get(ti), c.get("sck", pd.Series(dtype=float)).get(ti)
        return bool((fin(fh) and fh >= 45) or (fin(sh) and sh >= 65) or (fin(pk) and fin(sk) and pk >= 95 and sk >= 60)), fh

    def slow_high(k):
        """2차(느린 꺾임): k일 기준 2~10거래일 전 경보 신고가가 있고 그 뒤 신고가가 없으며 그 사이 장중 −2%가 아직 없었으면 그 인덱스"""
        for h in range(k - 1, max(-1, k - 11), -1):
            if bool(ishigh.iloc[h]):
                if k - h < 2:
                    return None
                ok, _ = warned(C.index[h])
                if not ok:
                    return None
                ref = float(C.iloc[h])
                if any(fin(float(L.iloc[j])) and float(L.iloc[j]) <= ref * 0.98 for j in range(h + 1, k)):
                    return None
                return h
        return None
    ev = []
    for t in c.index:
        k = pos.get(t)
        if k is None or k < 1:
            continue
        hi_t = C.index[k - 1]
        last = k == len(C) - 1
        lo_k, c_k, c_h = float(L.iloc[k]), float(C.iloc[k]), float(C.iloc[k - 1])
        if not (fin(lo_k) and fin(c_k) and fin(c_h)):
            continue
        # 꼭지
        if fin(C250.iloc[k - 1]) and c_h >= float(C250.iloc[k - 1]) * 0.9999 and hi_t in c.index:
            j = c.index.get_loc(hi_t)
            fh = F.iloc[j]
            sh = st.iloc[max(0, j - 10): j + 1].max()
            pk, sk = c.get("pkw", pd.Series(dtype=float)).get(hi_t), c.get("sck", pd.Series(dtype=float)).get(hi_t)
            warn = (fin(fh) and fh >= 45) or (fin(sh) and sh >= 65) or (fin(pk) and fin(sk) and pk >= 95 and sk >= 60)
            if warn and lo_k <= c_h * 0.99:
                state = "live" if (last and intraday) else ("confirmed" if c_k <= c_h * 0.99 else "cleared")
                lvl = 2 if lo_k <= c_h * 0.98 else 1
                ev.append({"d": t.strftime("%Y-%m-%d"), "k": "top", "s": state, "lvl": lvl, "ref": round(c_h, 1),
                           "lo": round((lo_k / c_h - 1) * 100, 2), "now": round((c_k / c_h - 1) * 100, 2),
                           "F": None if not fin(fh) else round(float(fh)), "stat": IA_TOP2 if lvl == 2 else IA_TOP})
                continue
        # 꼭지 2차(느린 꺾임): 경보 신고가 2~10거래일 뒤 처음으로 장중 신고가 대비 −2%
        h2 = slow_high(k)
        if h2 is not None:
            ref2 = float(C.iloc[h2])
            if lo_k <= ref2 * 0.98:
                state = "live" if (last and intraday) else ("confirmed" if c_k <= ref2 * 0.98 else "cleared")
                ev.append({"d": t.strftime("%Y-%m-%d"), "k": "top", "s": state, "lvl": 2, "slow": 1, "ref": round(ref2, 1),
                           "hd": C.index[h2].strftime("%Y-%m-%d"), "n": int(k - h2),
                           "lo": round((lo_k / ref2 - 1) * 100, 2), "now": round((c_k / ref2 - 1) * 100, 2), "stat": IA_TOP2S})
                continue
        # 바닥
        dd = c_k / float(C250.iloc[k]) - 1 if fin(C250.iloc[k]) else np.nan
        qk = q.get(t)
        if fin(dd) and dd <= -0.10 and fin(qk) and qk >= 65 and lo_k <= c_h * 0.97:
            ev.append({"d": t.strftime("%Y-%m-%d"), "k": "bottom", "s": "live" if (last and intraday) else "closed", "ref": round(c_h, 1),
                       "lo": round((lo_k / c_h - 1) * 100, 2), "now": round((c_k / c_h - 1) * 100, 2),
                       "q": round(float(qk)), "stat": IA_BOT})
    cur = ev[-1] if ev and ev[-1]["d"] == C.index[-1].strftime("%Y-%m-%d") else None
    # 빠른 장중 감시(fast_alert.py)용 기준: 마지막으로 마감된 날(j) 다음 거래일에 쓸 조건
    j = len(C) - 2 if intraday else len(C) - 1
    ctx = {"base": C.index[j].strftime("%Y-%m-%d"), "ref": round(float(C.iloc[j]), 2), "top": None, "bottom": None}
    try:
        tj = C.index[j]
        if fin(C250.iloc[j]) and float(C.iloc[j]) >= float(C250.iloc[j]) * 0.9999 and tj in c.index:
            jj = c.index.get_loc(tj)
            fh, sh = F.iloc[jj], st.iloc[max(0, jj - 10): jj + 1].max()
            pk, sk = c.get("pkw", pd.Series(dtype=float)).get(tj), c.get("sck", pd.Series(dtype=float)).get(tj)
            warn = (fin(fh) and fh >= 45) or (fin(sh) and sh >= 65) or (fin(pk) and fin(sk) and pk >= 95 and sk >= 60)
            ctx["top"] = {"on": bool(warn), "F": None if not fin(fh) else round(float(fh)), "st": None if not fin(sh) else round(float(sh))}
        h2 = slow_high(j + 1)
        if h2 is not None and j + 1 - h2 <= 10:
            ctx["top2"] = {"on": True, "ref": round(float(C.iloc[h2]), 2), "hd": C.index[h2].strftime("%Y-%m-%d"), "n": int(j + 1 - h2)}
        qn = q.iloc[-1] if len(q) else np.nan
        ddj = float(C.iloc[j]) / float(C250.iloc[j]) - 1 if fin(C250.iloc[j]) else np.nan
        ctx["bottom"] = {"on": bool(fin(qn) and qn >= 65 and fin(ddj) and ddj <= -0.10), "q": None if not fin(qn) else round(float(qn)), "dd": None if not fin(ddj) else round(ddj * 100, 1)}
    except Exception as e:  # noqa: BLE001
        print("ia ctx failed:", type(e).__name__, str(e)[:120])
    return cur, ev, ctx


def main() -> None:
    raw = yf.download(list(TICKERS), period="3y", interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=False)
    close = pd.DataFrame({n: raw[t]["Close"] for t, n in TICKERS.items()})
    vol = pd.DataFrame({n: raw[t]["Volume"] for t, n in TICKERS.items()})
    # 야후 코스피(^KS11)가 최근 날짜를 빠뜨리는 경우(중간 하루가 비거나 끝이 늦음): KODEX 200 등락률로 빈 날을 채움(근사)
    kp, k2c = close["KOSPI"].dropna(), close["K200"].dropna()
    px_est = []
    if len(kp) and len(k2c):
        recent = k2c.index[k2c.index > kp.index[-1] - pd.Timedelta(days=20)]
        for t in recent:
            if t in kp.index:
                continue
            prev = kp.index[kp.index < t]
            if not len(prev) or prev[-1] not in k2c.index:
                continue
            b = prev[-1]
            kp.loc[t] = float(kp.loc[b]) * float(k2c.loc[t]) / float(k2c.loc[b])
            kp = kp.sort_index()
            close.loc[t, "KOSPI"] = kp.loc[t]
            px_est.append(str(t.date()))
        if px_est:
            print("KOSPI filled from K200 for", px_est)
    d = pd.DataFrame({"px": close["KOSPI"]}).dropna()
    # 야후가 최근 1~2일 ETF 거래량을 늦게 채우는 경우가 있어, 빈 값·0은 직전 값으로 최대 2일 이어 붙인다
    val = {n: (close[n] * vol[n]).reindex(d.index).replace(0, np.nan).ffill(limit=2) for n in ("K200", "LEV", "INV", "INV2X")}
    print("last dates:", {n: (str(close[n].dropna().index[-1].date()) if close[n].notna().any() else None) for n in close},
          "| vol>0:", {n: (str(vol[n][vol[n] > 0].index[-1].date()) if (vol[n] > 0).any() else None) for n in ("K200", "LEV", "INV", "INV2X")})
    iv = val["INV"].fillna(0) + val["INV2X"].fillna(0)
    lv = val["LEV"].fillna(0)
    k2 = val["K200"]
    ok = (iv > 0) & (lv > 0) & (k2 > 0)
    d, iv, lv, k2 = d[ok], iv[ok], lv[ok], k2[ok]
    # 미국 자료는 미국 거래일만 남긴 뒤 계산한다(한국 휴일·미국 휴일이 섞이면 이동평균이 비게 됨)
    uq = pd.DataFrame({"sc": close["SQQQ"], "sv": vol["SQQQ"], "tc": close["TQQQ"], "tv": vol["TQQQ"]}).dropna()
    usq = (uq.sc * uq.sv) / (uq.sc * uq.sv + uq.tc * uq.tv)
    ndx = close["NDX"].dropna()
    us = pd.DataFrame({"vix": close["VIX"], "fg": fear_greed(), "sqr": usq.rolling(5).mean(),
                       "ugap": ndx / ndx.rolling(250).mean() - 1, "ur60": ndx.pct_change(60)}).sort_index().ffill()
    us.index = us.index + pd.Timedelta(days=1)  # 미국 종가는 한국 다음 날 아침에 알 수 있음
    uu = us.reindex(d.index.union(us.index)).ffill().reindex(d.index)
    d["vix_raw"] = uu["vix"]
    d["fg_raw"] = uu["fg"]
    d["vix_p"] = pct(uu["vix"])
    d["fgf"] = 100 - uu["fg"]
    d["kvol"] = pct(d.px.pct_change().rolling(20).std())
    d["sqs"] = pct(uu["sqr"])
    d["ugap"] = uu["ugap"]
    d["ur60"] = uu["ur60"]
    d["lev_rel"] = pct((lv / k2).rolling(5).mean())
    d["inv_rel"] = pct((iv / k2).rolling(5).mean())
    d["lev_abs"] = pct(np.log(lv.rolling(5).mean()))
    d["share_raw"] = (iv / (iv + lv)).rolling(5).mean()
    d["share"] = pct(d["share_raw"])
    d["gap"] = d.px / d.px.rolling(250).mean() - 1
    d["dd"] = d.px / d.px.rolling(250, min_periods=60).max() - 1
    d["r60"] = d.px.pct_change(60)
    d = d.dropna(subset=["lev_rel", "share", "gap", "r60", "kvol", "vix_p", "fgf", "sqs"])
    if len(d) < 60:
        raise SystemExit(f"not enough rows: {len(d)}")
    last = d.iloc[-1]
    phase = "down" if last.dd <= -0.10 else "up"
    now = datetime.now(KST)
    last_date = d.index[-1].strftime("%Y-%m-%d")
    intraday = last_date == now.strftime("%Y-%m-%d") and now.weekday() < 5 and (9, 0) <= (now.hour, now.minute) < (15, 40)
    h = d.tail(120)
    # 구간 판정용: 60일 최고가 대비, 추세 하락장(120일선 아래이고 120일선이 20거래일 전보다 낮음)
    dd60 = None; beartr = False
    try:
        h60 = float(d.px.rolling(60, min_periods=20).max().iloc[-1])
        dd60 = round((float(last.px) / h60 - 1) * 100, 1)
        ma120 = d.px.rolling(120, min_periods=120).mean()
        if len(ma120) >= 141 and ma120.iloc[-1] == ma120.iloc[-1] and ma120.iloc[-21] == ma120.iloc[-21]:
            beartr = bool(float(last.px) < float(ma120.iloc[-1]) and float(ma120.iloc[-1]) < float(ma120.iloc[-21]))
    except Exception as e:
        print("zone failed:", type(e).__name__, str(e)[:120])
    ohlc = {}  # 계기판 그래프의 시가·고가·저가·종가 (최근 5거래일, 코스피 누락 시 KODEX 200 비율로 근사)
    try:
        ko = raw["^KS11"][["Open", "High", "Low", "Close"]]
        zo = raw["069500.KS"][["Open", "High", "Low", "Close"]]
        for t in d.index[-5:]:
            cl = float(d.px.loc[t])
            r = ko.loc[t] if t in ko.index else None
            if r is not None and r.notna().all() and abs(float(r.Close) / cl - 1) < 0.002:
                ohlc[t.strftime("%y%m%d")] = [round(float(r.Open), 2), round(float(r.High), 2), round(float(r.Low), 2), round(cl, 2)]
            elif t in zo.index and zo.loc[t].notna().all():
                z = zo.loc[t]
                f = cl / float(z.Close)
                ohlc[t.strftime("%y%m%d")] = [round(float(z.Open) * f, 2), round(float(z.High) * f, 2), round(float(z.Low) * f, 2), round(cl, 2), "est"]
    except Exception as e:  # noqa: BLE001
        print("ohlc failed:", type(e).__name__, str(e)[:120])
    out = {
        "asof": last_date,
        "updated": now.strftime("%Y-%m-%d %H:%M"),
        "intraday": bool(intraday),
        "px_est": px_est,
        "ohlc": ohlc,
        "phase": phase,
        "px": round(float(last.px), 2),
        "gap": round(float(last.gap) * 100, 1),
        "dd": round(float(last.dd) * 100, 1),
        "dd60": dd60,
        "beartr": beartr,
        "r60": round(float(last.r60) * 100, 1),
        "lev_rel": int(round(float(last.lev_rel) * 100)),
        "lev_abs": int(round(float(last.lev_abs) * 100)),
        "inv_rel": int(round(float(last.inv_rel) * 100)),
        "share": int(round(float(last.share) * 100)),
        "share_raw": round(float(last.share_raw) * 100, 1),
        "kvol": int(round(float(last.kvol) * 100)),
        "sqs": int(round(float(last.sqs) * 100)),
        "ugap": round(float(last.ugap) * 100, 1),
        "ur60": round(float(last.ur60) * 100, 1),
        "vix_p": int(round(float(last.vix_p) * 100)),
        "fgf": int(round(float(last.fgf))),
        "vix_raw": round(float(last.vix_raw), 2),
        "fg_raw": round(float(last.fg_raw), 1),
        "hist": {
            "d": [x.strftime("%m-%d") for x in h.index],
            "lev_rel": [int(round(v * 100)) for v in h.lev_rel],
            "inv_rel": [int(round(v * 100)) for v in h.inv_rel],
            "share": [int(round(v * 100)) for v in h.share],
            "kvol": [int(round(v * 100)) for v in h.kvol],
            "sqs": [int(round(v * 100)) for v in h.sqs],
            "vix_p": [int(round(v * 100)) for v in h.vix_p],
            "fgf": [int(round(v)) for v in h.fgf],
            "px": [round(float(v), 1) for v in h.px],
        },
    }
    try:  # 하락 위험 신호·신호 구성 지표 (검색·개인 순매수·금융투자협회 주간값 포함)
        from peak_signals import compute
        out["peak"] = compute(d, now.date())
        print("peak", json.dumps({k: v for k, v in out["peak"].items() if k in ("sb", "st", "lb", "lt", "src")}, ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        print("peak failed:", type(e).__name__, str(e)[:200])
        out["peak"] = None
    try:  # 장중 알림 (경보·신호 구간 안에서만)
        out["ia"], out["ia_hist"], out["ia_ctx"] = intraday_alerts(raw, d, out.get("peak"), intraday)
        print("ia", json.dumps(out["ia"], ensure_ascii=False), "| hist", len(out["ia_hist"]), "| ctx", json.dumps(out["ia_ctx"], ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        print("ia failed:", type(e).__name__, str(e)[:200])
        out["ia"], out["ia_hist"], out["ia_ctx"] = None, [], None
    for k, v in list(out.items()):  # NaN은 JSON에 넣지 않는다
        if isinstance(v, float) and not np.isfinite(v):
            out[k] = None
    # 되돌림 방지: 이미 게시된 값보다 기준일이 앞서면(야후 자료가 잠시 빠지는 경우) 게시하지 않는다
    try:
        prev = requests.get("https://raw.githubusercontent.com/bummagic/KIS-MCP/humanindex-live/short.json" + "?t=" + str(int(time.time())), timeout=20).json()
        if prev.get("asof") and out.get("asof") and str(out["asof"]) < str(prev["asof"]):
            print(f"skip: asof {out['asof']} < published {prev['asof']} (source data incomplete)")
            sys.exit(1)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print("prev check failed:", type(e).__name__)
    os.makedirs("out", exist_ok=True)
    with open("out/short.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps({k: v for k, v in out.items() if k != "hist"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
