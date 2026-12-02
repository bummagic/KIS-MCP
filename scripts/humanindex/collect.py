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
    df.to_csv(path, index=False, compression="gzip", float_format="%.6g")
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



# ---------- 1. 구성종목 ----------
K200, NDX, KR_DATES = [], [], []
from concurrent.futures import ThreadPoolExecutor


def getj(url, tries=3):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=20)
            if r.status_code == 200 and r.text.strip():
                return r.json()
            last = f"HTTP {r.status_code}"
            if r.status_code in (400, 404):
                return None
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
        time.sleep(1 + i)
    raise RuntimeError(f"{url} -> {last}")


def num(x):
    try:
        return float(str(x).replace(",", "").replace("+", "").replace("%", ""))
    except ValueError:
        return float("nan")


@section("kospi200_list")
def _():
    global K200
    rows, src = [], None
    try:
        for p in (1, 2, 3):
            js = getj(f"https://m.stock.naver.com/api/index/KPI200/enrollStocks?page={p}&pageSize=100")
            st = (js or {}).get("stocks") or []
            rows += [(x["itemCode"], x.get("stockName", "")) for x in st]
            if len(st) < 100:
                break
        src = "naver enrollStocks(KPI200)"
    except Exception as e:  # noqa: BLE001
        print("enrollStocks failed:", e)
        rows = []
    if len(rows) < 150:
        rows = []
        for p in (1, 2, 3):
            js = getj(f"https://m.stock.naver.com/api/stocks/marketValue/KOSPI?page={p}&pageSize=100")
            for x in (js or {}).get("stocks") or []:
                if x.get("stockEndType", "stock") == "stock" and str(x["itemCode"]).endswith("0"):
                    rows.append((x["itemCode"], x.get("stockName", "")))
        rows = rows[:200]
        src = "naver KOSPI market-cap top 200 (approximation of KOSPI200)"
    if len(rows) < 150:
        raise RuntimeError(f"only {len(rows)} constituents")
    df = pd.DataFrame(rows, columns=["code", "name"]).drop_duplicates("code")
    save(df, "kospi200_list")
    K200 = df.code.tolist()
    return {"n": len(df), "source": src, "head": df.head(5).values.tolist()}


@section("nasdaq100_list")
def _():
    global NDX
    best, src = None, None
    for u in ("https://en.wikipedia.org/wiki/Nasdaq-100", "https://en.wikipedia.org/wiki/List_of_Nasdaq-100_companies",
              "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies", "https://www.slickcharts.com/nasdaq100"):
        try:
            r = requests.get(u, headers=UA, timeout=30)
            if r.status_code != 200:
                print("list", u, r.status_code)
                continue
            for t in pd.read_html(io.StringIO(r.text)):
                cols = [str(c) for c in t.columns]
                key = next((c for c in cols if c.split("[")[0].strip() in ("Ticker", "Symbol")), None)
                if key and 90 <= len(t) <= 115:
                    namecol = next((c for c in cols if c.split("[")[0].strip() in ("Company", "Security", "Name")), None)
                    best = pd.DataFrame({"ticker": t[key].astype(str).str.strip(), "name": t[namecol] if namecol else ""})
                    src = u
                    break
        except Exception as e:  # noqa: BLE001
            print("list", u, "failed:", str(e)[:120])
        if best is not None:
            break
    if best is None:
        raise RuntimeError("constituent table not found")
    save(best, "nasdaq100_list")
    NDX = best.ticker.tolist()
    return {"n": len(best), "source": src, "head": NDX[:8]}


# ---------- 2. 가격 ----------
def yf_prices(tickers):
    import yfinance as yf
    frames, fail = [], []
    for i in range(0, len(tickers), 40):
        chunk = tickers[i:i + 40]
        data = yf.download(chunk, start=START, auto_adjust=True, group_by="ticker", threads=True, progress=False)
        for t in chunk:
            try:
                d = data[t] if isinstance(data.columns, pd.MultiIndex) else data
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


@section("indices")
def _():
    global KR_DATES
    idx = {"^KS11": "KOSPI", "^KS200": "KOSPI200", "^KQ11": "KOSDAQ", "^NDX": "NDX", "^GSPC": "SPX", "^VIX": "VIX",
           "069500.KS": "KODEX200", "122630.KS": "KODEX_LEV", "252670.KS": "KODEX_INV2X", "114800.KS": "KODEX_INV", "QQQ": "QQQ", "TQQQ": "TQQQ", "SQQQ": "SQQQ"}
    df, fail = yf_prices(list(idx))
    if not len(df):
        raise RuntimeError("no index data")
    df["name"] = df.ticker.map(idx)
    save(df, "indices")
    KR_DATES = sorted(df[df.ticker == "069500.KS"].Date.astype(str).str[:10].str.replace("-", "").tolist())
    return {"rows": len(df), "tickers": int(df.ticker.nunique()), "failed": fail, "kr_days": len(KR_DATES)}


@section("prices_kr")
def _():
    codes = K200[:5] if PROBE else K200
    if not codes:
        raise RuntimeError("no constituent list")
    df, f = yf_prices([c + ".KS" for c in codes])
    if not len(df):
        raise RuntimeError("no kr prices")
    df["ticker"] = df.ticker.str.replace(".KS", "", regex=False)
    save(df, "prices_kr")
    return {"rows": len(df), "tickers": int(df.ticker.nunique()), "from": str(df.Date.min())[:10], "to": str(df.Date.max())[:10], "failed": f[:40], "note": "수정주가(yfinance auto_adjust)"}


@section("prices_us")
def _():
    t = NDX[:5] if PROBE else NDX
    if not t:
        raise RuntimeError("no constituent list")
    df, fail = yf_prices([x.replace(".", "-") for x in t])
    if not len(df):
        raise RuntimeError("no us prices")
    save(df, "prices_us")
    return {"rows": len(df), "tickers": int(df.ticker.nunique()), "from": str(df.Date.min())[:10], "to": str(df.Date.max())[:10], "failed": fail[:40]}


# ---------- 3. 투자자별 순매수 (네이버 증권) ----------
FLOW_START = "20240101" if PROBE else ymd(START)


def stock_flow(code):
    """종목별 일별 개인·외국인·기관 순매수 수량(주)과 당시 종가(수정 전)."""
    rows, biz = [], ymd((pd.Timestamp(END) + pd.Timedelta(days=1)).date().isoformat())
    for _ in range(80):
        js = getj(f"https://m.stock.naver.com/api/stock/{code}/trend?pageSize=60&bizdate={biz}")
        if not js:
            break
        for x in js:
            rows.append((code, x["bizdate"], num(x.get("individualPureBuyQuant")), num(x.get("foreignerPureBuyQuant")),
                         num(x.get("organPureBuyQuant")), num(x.get("closePrice")), num(x.get("accumulatedTradingVolume")), num(x.get("foreignerHoldRatio"))))
        first = min(x["bizdate"] for x in js)
        if first <= FLOW_START or len(js) < 60 or first >= biz:
            break
        biz = first
        time.sleep(0.05)
    return rows


@section("flow_stock")
def _():
    codes = K200[:3] if PROBE else K200
    if not codes:
        raise RuntimeError("no constituent list")
    rows, fail = [], []

    def one(c):
        try:
            return stock_flow(c)
        except Exception as e:  # noqa: BLE001
            return ("ERR", c, str(e)[:100])

    with ThreadPoolExecutor(5) as ex:
        for res in ex.map(one, codes):
            if res and res[0] == "ERR":
                fail.append(res[1:])
            else:
                rows += res
    df = pd.DataFrame(rows, columns=["code", "date", "ind_qty", "for_qty", "inst_qty", "close_raw", "volume", "foreign_ratio"]).drop_duplicates(["code", "date"])
    df = df[df.date >= FLOW_START].sort_values(["code", "date"])
    if not len(df):
        raise RuntimeError(f"no per-stock flow; fails={fail[:3]}")
    save(df, "flow_stock")
    return {"rows": len(df), "tickers": int(df.code.nunique()), "from": df.date.min(), "to": df.date.max(), "unit": "주(수량), close_raw는 당시 종가", "failed": fail[:20], "source": "m.stock.naver.com trend"}


@section("flow_market")
def _():
    days = [d for d in KR_DATES if d >= FLOW_START]
    if PROBE:
        days = days[-15:] + days[:5]
    if not days:
        raise RuntimeError("no trading-day list")
    jobs = [(mk, d) for mk in ("KOSPI", "KOSDAQ") for d in days]

    def one(job):
        mk, d = job
        try:
            js = getj(f"https://m.stock.naver.com/api/index/{mk}/trend?bizdate={d}")
            if not js or js.get("bizdate") != d:
                return None
            return (mk, d, num(js.get("personalValue")), num(js.get("foreignValue")), num(js.get("institutionalValue")))
        except Exception:  # noqa: BLE001
            return None

    with ThreadPoolExecutor(6) as ex:
        res = [r for r in ex.map(one, jobs) if r]
    df = pd.DataFrame(res, columns=["market", "date", "individual", "foreign", "institution"]).sort_values(["market", "date"])
    if len(df) < 10:
        raise RuntimeError(f"market flow rows {len(df)} of {len(jobs)}")
    save(df, "flow_market")
    return {"rows": len(df), "asked": len(jobs), "from": df.date.min(), "to": df.date.max(), "unit": "억 원", "tail": df.tail(2).values.tolist(), "source": "m.stock.naver.com index trend"}


# ---------- 4. 신용잔고·예탁금 (네이버 증권 증시자금동향) ----------
@section("deposit_credit")
def _():
    r = requests.get("https://finance.naver.com/sise/sise_deposit.naver", headers=UA, timeout=30)
    r.encoding = "utf-8"
    t = r.text
    apis = sorted(set(re.findall(r'["\'(](/?(?:api|front-api)/[A-Za-z0-9_/\-.?=&%]+)', t)))[:40]
    plain = t.replace('\\"', '"')
    i = plain.find("고객예탁금")
    dates = re.findall(r'20\d{2}[.\-]?\d{2}[.\-]?\d{2}', plain)
    keys = sorted(set(re.findall(r'"([A-Za-z]*(?:[Dd]eposit|[Cc]redit|[Ll]oan)[A-Za-z]*)"', plain)))[:40]
    j = plain.find(keys[0]) if keys else -1
    info = {"len": len(t), "apis": apis, "keys": keys, "n_dates": len(dates), "dates": dates[:3] + dates[-3:],
            "sample": re.sub(r"\s+", " ", plain[max(j - 300, 0):j + 700]) if j >= 0 else ""}
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S):
        tds = [re.sub(r"<[^>]+>", "", x).replace(",", "").strip() for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S)]
        if len(tds) >= 5 and re.match(r"\d{2,4}[.\-]\d{2}[.\-]\d{2}", tds[0]):
            rows.append(tds[:11])
    tried = {}
    for u in ("https://stock.naver.com/api/domestic/market/deposit", "https://stock.naver.com/api/market/stock/kr/deposit",
              "https://m.stock.naver.com/api/domestic/deposit?page=1&pageSize=20", "https://m.stock.naver.com/api/index/deposit?page=1&pageSize=20",
              "https://m.stock.naver.com/api/domestic/market/deposit?page=1&pageSize=20", "https://m.stock.naver.com/api/market/deposit?page=1&pageSize=20",
              "https://api.stock.naver.com/domestic/deposit?page=1&pageSize=20", "https://api.stock.naver.com/market/deposit?page=1&pageSize=20"):
        try:
            rr = requests.get(u, headers=UA, timeout=15)
            tried[u] = [rr.status_code, rr.text[:150] if rr.status_code == 200 and rr.text.lstrip()[:1] in "[{" else ""]
        except Exception as e:  # noqa: BLE001
            tried[u] = [type(e).__name__]
    info["tried"] = tried
    info["html_rows"] = len(rows)
    info["row_head"] = rows[:2]
    if rows:
        save(pd.DataFrame(rows), "deposit_credit_recent")
    return info


print(json.dumps({k: v.get("ok") for k, v in STATUS["sections"].items()}, ensure_ascii=False))
if not any(v.get("ok") for v in STATUS["sections"].values()):
    sys.exit(1)
