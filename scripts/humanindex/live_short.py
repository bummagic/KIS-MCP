"""인간지표 단기 눈금(10~20일) 계산. 조회 전용: 시세·거래량만 읽는다.

출력: out/short.json  (계기판이 읽는 값)
정의는 백테스트(인간지표-단기눈금-기간시험)와 같다.
  - 국면: 코스피가 250거래일 평균 위/아래 + 60거래일 수익률 부호
  - 레버리지 열기: KODEX 레버리지 거래대금 ÷ KODEX 200 거래대금, 5일 평균, 직전 249일 대비 백분위
  - 하락 베팅 비중: (인버스+곱버스) ÷ (인버스+곱버스+레버리지) 거래대금, 같은 방식
거래대금은 종가×거래량 근사. 장중에는 당일 값이 진행 중인 값이다.
"""
import json
import os
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd
import yfinance as yf

TICKERS = {"^KS11": "KOSPI", "069500.KS": "K200", "122630.KS": "LEV", "114800.KS": "INV", "252670.KS": "INV2X"}
KST = timezone(timedelta(hours=9))


def pct(s: pd.Series) -> pd.Series:
    return s.rolling(250).apply(lambda x: (x[:-1] < x[-1]).mean(), raw=True)


def main() -> None:
    raw = yf.download(list(TICKERS), period="3y", interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=False)
    close = pd.DataFrame({n: raw[t]["Close"] for t, n in TICKERS.items()})
    vol = pd.DataFrame({n: raw[t]["Volume"] for t, n in TICKERS.items()})
    d = pd.DataFrame({"px": close["KOSPI"]}).dropna()
    val = {n: (close[n] * vol[n]).reindex(d.index) for n in ("K200", "LEV", "INV", "INV2X")}
    iv = val["INV"].fillna(0) + val["INV2X"].fillna(0)
    lv = val["LEV"].fillna(0)
    k2 = val["K200"]
    ok = (iv > 0) & (lv > 0) & (k2 > 0)
    d, iv, lv, k2 = d[ok], iv[ok], lv[ok], k2[ok]
    d["lev_rel"] = pct((lv / k2).rolling(5).mean())
    d["lev_abs"] = pct(np.log(lv.rolling(5).mean()))
    d["share_raw"] = (iv / (iv + lv)).rolling(5).mean()
    d["share"] = pct(d["share_raw"])
    d["gap"] = d.px / d.px.rolling(250).mean() - 1
    d["r60"] = d.px.pct_change(60)
    d = d.dropna(subset=["lev_rel", "share", "gap", "r60"])
    if len(d) < 60:
        raise SystemExit(f"not enough rows: {len(d)}")
    last = d.iloc[-1]
    phase = "up" if (last.gap > 0 and last.r60 > 0) else "down" if (last.gap < 0 and last.r60 < 0) else "mixed"
    now = datetime.now(KST)
    last_date = d.index[-1].strftime("%Y-%m-%d")
    intraday = last_date == now.strftime("%Y-%m-%d") and now.weekday() < 5 and (9, 0) <= (now.hour, now.minute) < (15, 40)
    h = d.tail(120)
    out = {
        "asof": last_date,
        "updated": now.strftime("%Y-%m-%d %H:%M"),
        "intraday": bool(intraday),
        "phase": phase,
        "px": round(float(last.px), 2),
        "gap": round(float(last.gap) * 100, 1),
        "r60": round(float(last.r60) * 100, 1),
        "lev_rel": int(round(float(last.lev_rel) * 100)),
        "lev_abs": int(round(float(last.lev_abs) * 100)),
        "share": int(round(float(last.share) * 100)),
        "share_raw": round(float(last.share_raw) * 100, 1),
        "hist": {
            "d": [x.strftime("%m-%d") for x in h.index],
            "lev_rel": [int(round(v * 100)) for v in h.lev_rel],
            "share": [int(round(v * 100)) for v in h.share],
            "px": [round(float(v), 1) for v in h.px],
        },
    }
    os.makedirs("out", exist_ok=True)
    with open("out/short.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps({k: v for k, v in out.items() if k != "hist"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
