"""인간지표 백테스트용 과거 자료 수집 (GitHub Actions에서 실행).

코스피200·나스닥100 종목의 일별 가격, 한국 시장·종목의 투자자별 순매수,
신용융자 잔고·예탁금을 공개 출처에서 받아 out/ 폴더에 csv.gz로 저장한다.
조회 전용이며 한국투자증권 키나 계좌 기능은 쓰지 않는다.
각 구간은 서로 독립이고, 실패한 구간은 status.json에 이유를 남기고 넘어간다.
"""
import io, json, os, re, sys, time, traceback
from datetime import date, datetime
import pandas as pd
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "config.json")))
MODE = os.environ.get("HI_MODE") or CFG.get("mode", "probe")
START = CFG.get("start", "2015-01-01")
END = date.today().isoformat()
PROBE = MODE == "probe"
OUT = "out"
os.makedirs(OUT, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"}
STATUS = {"mode": MODE, "start": START, "end": END, "ran_at": datetime.utcnow().isoformat() + "Z", "sections": {}}


def save(df, name):
    path = os.path.join(OUT, name + ".csv.gz")
    df.to_csv(path, index=False, compression="gzip")
    return path


def section(name):
    def deco(fn):
        t0 = time.time()
        try:
            info = fn() or {}
            info["ok"] = True
        except Exception as e:  # noqa: BLE001
            info = {"ok": False, "error": f"{type(e).__name__}: {e}"[:500], "trace": traceback.format_exc()[-800:]}
        info["sec"] = round(time.time() - t0, 1)
        STATUS["sections"][name] = info
        print(f"[{name}] {json.dumps({k: v for k, v in info.items() if k != 'trace'}, ensure_ascii=False)}", flush=True)
        json.dump(STATUS, open(os.path.join(OUT, "status.json"), "w"), ensure_ascii=False, indent=1)
        return fn
    return deco


def ymd(s):
    return s.replace("-", "")



# ---------- 0. 접속 점검 (mode=debug) ----------
if MODE == "debug":
    urls = [
        "https://m.stock.naver.com/api/stock/005930/trend?pageSize=60&bizdate=20160115",
        "https://m.stock.naver.com/api/stock/005930/trend?pageSize=100&bizdate=20100115",
        "https://m.stock.naver.com/api/stock/005930/trend?pageSize=10&page=300",
        "https://m.stock.naver.com/api/index/KOSPI/trend?pageSize=10",
        "https://m.stock.naver.com/api/index/KOSPI/trend?pageSize=10&bizdate=20160115",
        "https://finance.naver.com/sise/sise_deposit.naver?page=1",
        "https://finance.naver.com/sise/sise_deposit.naver?page=2",
        "https://finance.naver.com/sise/sise_deposit.naver?page=150",
        "https://finance.naver.com/sise/investorDealTrendDay.naver",
        "https://stock.naver.com/api/domestic/market/deposit?page=1&pageSize=20",
        "https://m.stock.naver.com/api/stock/AAPL.O/trend?pageSize=5",
    ]
    for u in urls:
        try:
            r = requests.get(u, headers=UA, timeout=20)
            r.encoding = "utf-8"
            t = r.text
            body = re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", t, flags=re.S))
            i = max(body.find("날짜"), 0)
            n = t.count('"bizdate"')
            dates = re.findall(r'"bizdate":"(\d{8})"', t)
            print("DEBUG", r.status_code, len(t), u, "| n=", n, dates[:1], dates[-1:], "|", body[i:i + 500], flush=True)
        except Exception as e:  # noqa: BLE001
            print("DEBUG ERR", u, type(e).__name__, str(e)[:150], flush=True)
    try:
        html = requests.get("https://en.wikipedia.org/wiki/Nasdaq-100", headers=UA, timeout=30).text
        for t in pd.read_html(io.StringIO(html)):
            print("DEBUG WIKI", len(t), [str(c) for c in t.columns][:8], flush=True)
    except Exception as e:  # noqa: BLE001
        print("DEBUG WIKI ERR", e)
    sys.exit(0)

# ---------- 1. 구성종목 ----------
K200, NDX = [], []


@section("kospi200_list")
def _():
    global K200
    src, rows = None, []
    try:
        from pykrx import stock
        codes = list(stock.get_index_portfolio_deposit_file("1028"))
        if len(codes) >= 150:
            rows = [(c, stock.get_market_ticker_name(c)) for c in codes]
            src = "pykrx(KRX)"
    except Exception as e:  # noqa: BLE001
        print("pykrx list failed:", e)
    if not rows:
        seen = {}
        for p in range(1, 22):
            r = requests.get(f"https://finance.naver.com/sise/entryJongmok.naver?type=KPI200&page={p}", headers=UA, timeout=20)
            r.encoding = "euc-kr"
            for code, name in re.findall(r'code=(\d{6})"[^>]*>([^<]+)</a>', r.text):
                seen[code] = name.strip()
            time.sleep(0.2)
        rows = list(seen.items())
        src = "naver"
    if len(rows) < 150:
        raise RuntimeError(f"only {len(rows)} constituents")
    df = pd.DataFrame(rows, columns=["code", "name"])
    save(df, "kospi200_list")
    K200 = df.code.tolist()
    return {"n": len(df), "source": src}


@section("nasdaq100_list")
def _():
    global NDX
    html = requests.get("https://en.wikipedia.org/wiki/Nasdaq-100", headers=UA, timeout=30).text
    tabs = pd.read_html(io.StringIO(html))
    best = None
    for t in tabs:
        cols = [str(c) for c in t.columns]
        for key in ("Ticker", "Symbol"):
            if key in cols and 90 <= len(t) <= 110:
                best = t.rename(columns={key: "ticker"})
        if best is not None:
            break
    if best is None:
        raise RuntimeError("constituent table not found")
    namecol = next((c for c in best.columns if str(c) in ("Company", "Security")), None)
    df = pd.DataFrame({"ticker": best.ticker.astype(str).str.strip(), "name": best[namecol] if namecol else ""})
    save(df, "nasdaq100_list")
    NDX = df.ticker.tolist()
    return {"n": len(df), "source": "wikipedia"}


# ---------- 2. 가격 ----------
def yf_prices(tickers, label):
    import yfinance as yf
    frames, fail = [], []
    for i in range(0, len(tickers), 40):
        chunk = tickers[i:i + 40]
        data = yf.download(chunk, start=START, auto_adjust=True, group_by="ticker", threads=True, progress=False)
        for t in chunk:
            try:
                d = data[t] if len(chunk) > 1 else data
                if isinstance(d.columns, pd.MultiIndex):
                    d = d.droplevel(0, axis=1) if t in d.columns.get_level_values(0) else d.droplevel(1, axis=1)
                d = d.dropna(subset=["Close"])
                if len(d) == 0:
                    fail.append(t)
                    continue
                d = d.reset_index()[["Date", "Open", "High", "Low", "Close", "Volume"]]
                d.insert(0, "ticker", t)
                frames.append(d)
            except Exception:  # noqa: BLE001
                fail.append(t)
        time.sleep(1)
    df = pd.concat(frames) if frames else pd.DataFrame()
    return df, fail


@section("prices_kr")
def _():
    codes = K200[:5] if PROBE else K200
    if not codes:
        raise RuntimeError("no constituent list")
    src = "yfinance"
    df, fail = pd.DataFrame(), list(codes)
    try:
        df, f = yf_prices([c + ".KS" for c in codes], "kr")
        if len(df):
            df["ticker"] = df.ticker.str.replace(".KS", "", regex=False)
        fail = [x.replace(".KS", "") for x in f]
    except Exception as e:  # noqa: BLE001
        print("yfinance kr failed:", e)
    if fail:
        import FinanceDataReader as fdr
        extra, still = [], []
        for c in fail:
            try:
                d = fdr.DataReader(c, START).reset_index()
                d = d.rename(columns={d.columns[0]: "Date"})[["Date", "Open", "High", "Low", "Close", "Volume"]]
                d.insert(0, "ticker", c)
                extra.append(d)
            except Exception:  # noqa: BLE001
                still.append(c)
            time.sleep(0.1)
        if extra:
            df = pd.concat([df] + extra)
            src += "+fdr(naver)"
        fail = still
    if not len(df):
        raise RuntimeError("no kr prices")
    save(df, "prices_kr")
    return {"rows": len(df), "tickers": int(df.ticker.nunique()), "from": str(df.Date.min())[:10], "to": str(df.Date.max())[:10], "failed": fail[:30], "source": src}


@section("prices_us")
def _():
    t = NDX[:5] if PROBE else NDX
    if not t:
        raise RuntimeError("no constituent list")
    df, fail = yf_prices([x.replace(".", "-") for x in t], "us")
    if not len(df):
        raise RuntimeError("no us prices")
    save(df, "prices_us")
    return {"rows": len(df), "tickers": int(df.ticker.nunique()), "from": str(df.Date.min())[:10], "to": str(df.Date.max())[:10], "failed": fail[:30]}


@section("indices")
def _():
    idx = {"^KS11": "KOSPI", "^KS200": "KOSPI200", "^KQ11": "KOSDAQ", "^NDX": "NDX", "^GSPC": "SPX", "^VIX": "VIX",
           "069500.KS": "KODEX200", "122630.KS": "KODEX_LEV", "252670.KS": "KODEX_INV2X", "114800.KS": "KODEX_INV", "QQQ": "QQQ", "TQQQ": "TQQQ", "SQQQ": "SQQQ"}
    df, fail = yf_prices(list(idx), "idx")
    if not len(df):
        raise RuntimeError("no index data")
    df["name"] = df.ticker.map(idx)
    save(df, "indices")
    return {"rows": len(df), "tickers": int(df.ticker.nunique()), "failed": fail}


# ---------- 3. 투자자별 순매수 ----------
def naver_market_flow(sosok, max_pages):
    rows, stop = [], False
    for p in range(1, max_pages + 1):
        r = requests.get(f"https://finance.naver.com/sise/investorDealTrendDay.naver?bizdate={ymd(END)}&sosok={sosok}&page={p}", headers=UA, timeout=20)
        r.encoding = "euc-kr"
        got = 0
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S):
            tds = [re.sub(r"<[^>]+>", "", x).replace(",", "").strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)]
            if len(tds) >= 4 and re.fullmatch(r"\d{2}\.\d{2}\.\d{2}", tds[0]):
                d = "20" + tds[0].replace(".", "-")
                try:
                    rows.append((d, float(tds[1]), float(tds[2]), float(tds[3])))
                    got += 1
                except ValueError:
                    pass
                if d < START:
                    stop = True
        if got == 0 or stop:
            break
        time.sleep(0.12)
    df = pd.DataFrame(rows, columns=["date", "individual", "foreign", "institution"]).drop_duplicates("date")
    return df[df.date >= START].sort_values("date")


@section("flow_market")
def _():
    out, src = [], None
    try:
        from pykrx import stock
        for mk in ("KOSPI", "KOSDAQ"):
            d = stock.get_market_trading_value_by_date(ymd("2024-01-01" if PROBE else START), ymd(END), mk)
            if len(d) < 50:
                raise RuntimeError("pykrx market flow empty")
            d = d.reset_index()
            d = d.rename(columns={d.columns[0]: "date", "개인": "individual", "외국인합계": "foreign", "기관합계": "institution"})
            d["date"] = d.date.astype(str).str[:10]
            for c in ("individual", "foreign", "institution"):
                d[c] = d[c] / 1e8  # 억 원
            d["market"] = mk
            out.append(d[["market", "date", "individual", "foreign", "institution"]])
        src = "pykrx(KRX)"
    except Exception as e:  # noqa: BLE001
        print("pykrx market flow failed:", e)
        out = []
    if not out:
        for sosok, mk in (("01", "KOSPI"), ("02", "KOSDAQ")):
            d = naver_market_flow(sosok, 5 if PROBE else 330)
            d.insert(0, "market", mk)
            out.append(d)
        src = "naver"
    df = pd.concat(out)
    if len(df) < 20:
        raise RuntimeError(f"market flow rows {len(df)}")
    save(df, "flow_market")
    return {"rows": len(df), "from": df.date.min(), "to": df.date.max(), "unit": "억 원", "source": src}


@section("flow_stock")
def _():
    from pykrx import stock
    codes = K200[:3] if PROBE else K200
    if not codes:
        raise RuntimeError("no constituent list")
    frames, fail = [], []
    s = ymd("2024-01-01" if PROBE else START)
    for c in codes:
        try:
            d = stock.get_market_trading_value_by_date(s, ymd(END), c)
            if len(d) == 0:
                fail.append(c)
                continue
            d = d.reset_index()
            d = d.rename(columns={d.columns[0]: "date", "개인": "individual", "외국인합계": "foreign", "기관합계": "institution"})
            d["date"] = d.date.astype(str).str[:10]
            d.insert(0, "code", c)
            frames.append(d[["code", "date", "individual", "foreign", "institution"]])
        except Exception as e:  # noqa: BLE001
            fail.append(c)
            if len(fail) >= 5 and not frames:
                raise RuntimeError(f"pykrx per-stock flow failing: {e}")
        time.sleep(0.3)
    if not frames:
        raise RuntimeError("no per-stock flow")
    df = pd.concat(frames)
    save(df, "flow_stock")
    return {"rows": len(df), "tickers": int(df.code.nunique()), "from": df.date.min(), "to": df.date.max(), "unit": "원", "failed": fail[:30], "source": "pykrx(KRX)"}


# ---------- 4. 신용융자·예탁금 (금융투자협회 종합통계) ----------
def kofia(obj_nm, start, end):
    url = "https://freesis.kofia.or.kr/meta/getMetaDataList.do"
    body = {"dmSearch": {"tmpV40": "1000000", "tmpV41": "1", "tmpV1": "D", "tmpV45": ymd(start), "tmpV46": ymd(end), "OBJ_NM": obj_nm}}
    r = requests.post(url, json=body, headers={**UA, "Content-Type": "application/json", "Referer": "https://freesis.kofia.or.kr/"}, timeout=40)
    r.raise_for_status()
    js = r.json()
    rows = js.get("ds1") or []
    if not rows:
        raise RuntimeError(f"empty: {str(js)[:200]}")
    return pd.DataFrame(rows)


@section("kofia_credit")
def _():
    df = kofia("STATSCU0100000070BO", "2024-01-01" if PROBE else START, END)
    save(df, "kofia_credit")
    return {"rows": len(df), "cols": list(df.columns)[:12], "head": df.head(2).to_dict("records")}


@section("kofia_funds")
def _():
    df = kofia("STATSCU0100000060BO", "2024-01-01" if PROBE else START, END)
    save(df, "kofia_funds")
    return {"rows": len(df), "cols": list(df.columns)[:12], "head": df.head(2).to_dict("records")}


print(json.dumps({k: v.get("ok") for k, v in STATUS["sections"].items()}, ensure_ascii=False))
if not any(v.get("ok") for v in STATUS["sections"].values()):
    sys.exit(1)
