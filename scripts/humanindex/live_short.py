"""인간지표 단기 눈금(10~20일) 계산. 조회 전용: 시세·거래량만 읽는다.

출력: out/short.json  (계기판이 읽는 값)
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
    out = {
        "asof": last_date,
        "updated": now.strftime("%Y-%m-%d %H:%M"),
        "intraday": bool(intraday),
        "px_est": px_est,
        "phase": phase,
        "px": round(float(last.px), 2),
        "gap": round(float(last.gap) * 100, 1),
        "dd": round(float(last.dd) * 100, 1),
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
    try:  # 꼭지 경보·신호 구성 지표 (검색·개인 순매수·금융투자협회 주간값 포함)
        from peak_signals import compute
        out["peak"] = compute(d, now.date())
        print("peak", json.dumps({k: v for k, v in out["peak"].items() if k in ("sb", "st", "lb", "lt", "src")}, ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        print("peak failed:", type(e).__name__, str(e)[:200])
        out["peak"] = None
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
