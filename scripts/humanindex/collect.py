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



# ---------- 0. 종목토론방 접속 점검 (mode=probe_board) ----------
if MODE == "probe_board":
    base = "https://stock.naver.com/api/community/discussion/posts/by-item?discussionType={t}&itemCode={c}&isHolderOnly=false&excludesItemNews=false&isItemNewsOnly=false&pageSize={n}&offset={o}"
    tests = [("domesticStock", "005930", 20, 0), ("domesticStock", "005930", 100, 0), ("domesticStock", "005930", 20, 1000), ("domesticStock", "005930", 20, 100000),
             ("domesticStock", "005930", 20, 3000000), ("domesticStock", "003490", 20, 50000), ("domesticIndex", "KOSPI", 20, 0), ("domesticIndex", "KOSPI", 20, 20000)]
    for t, c, n, o in tests:
        u = base.format(t=t, c=c, n=n, o=o)
        try:
            r = requests.get(u, headers={**UA, "Referer": "https://stock.naver.com/"}, timeout=20)
            txt = r.text
            try:
                js = r.json()
            except Exception:  # noqa: BLE001
                js = None
            info = ""
            if isinstance(js, dict):
                keys = list(js.keys())
                posts = None
                for k in ("posts", "result", "items", "data", "list"):
                    v = js.get(k)
                    if isinstance(v, list):
                        posts = v
                        break
                    if isinstance(v, dict):
                        for k2, v2 in v.items():
                            if isinstance(v2, list):
                                posts = v2
                                keys.append(k + "." + k2 + ":" + ",".join(x for x in v.keys()))
                                break
                if posts:
                    p0 = posts[0]
                    safe = {k: (v if isinstance(v, (int, float, bool)) or (isinstance(v, str) and (len(v) < 40 and ("At" in k or "date" in k.lower() or "Type" in k))) else type(v).__name__) for k, v in p0.items()}
                    tk = next((k for k in p0 if "At" in k or "date" in k.lower()), None)
                    info = f"n={len(posts)} first_time={p0.get(tk)} last_time={posts[-1].get(tk)} fields={safe}"
                print("BOARD", r.status_code, t, c, "size", n, "offset", o, "| keys", keys, "|", info or txt[:300], flush=True)
            else:
                print("BOARD", r.status_code, t, c, n, o, "|", txt[:300], flush=True)
        except Exception as e:  # noqa: BLE001
            print("BOARD ERR", t, c, o, type(e).__name__, str(e)[:150], flush=True)
        time.sleep(0.5)
    sys.exit(0)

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


# ---------- 1-1. 검색량 (NAVER API HUB 검색어 트렌드, mode=search) ----------
if MODE in ("search", "search_market"):
    @section("search_trend")
    def _():
        cid, sec = os.environ.get("NAVER_CLIENT_ID", "").strip(), os.environ.get("NAVER_CLIENT_SECRET", "").strip()
        if not cid or not sec:
            raise RuntimeError("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 비밀값이 없습니다")
        url = "https://naverapihub.apigw.ntruss.com/search-trend/v1/search"
        hdr = {"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": sec, "Content-Type": "application/json"}
        s0 = max(START, "2016-01-01")
        names = dict(pd.read_csv(os.path.join(OUT, "kospi200_list.csv.gz"), dtype=str).values.tolist()) if K200 else {}
        market = {"M_주식": ["주식"], "M_코스피": ["코스피"], "M_빚투": ["빚투"], "M_반대매매": ["반대매매"], "M_곱버스": ["곱버스"],
                  "M_주식폭락": ["주식 폭락", "증시 폭락", "코스피 폭락"], "M_계좌개설": ["주식 계좌 개설", "증권 계좌 개설", "주식 계좌"],
                  "M_레버리지": ["레버리지 ETF", "KODEX 레버리지"], "M_인버스": ["인버스", "KODEX 인버스"], "M_주식하는법": ["주식 하는법", "주식 시작", "주식 초보"],
                  "M_신용대출": ["신용대출", "마이너스통장"], "M_손절": ["손절", "물타기"],
                  # 의도별 묶음: 검색한 사람이 어떤 처지인지로 나눈다
                  "I_물린사람": ["물타기", "물타기 계산기", "평단가 계산기", "주식 물렸을때", "주식 손실", "주식 반토막", "주식 본전", "주식 존버", "손절 타이밍", "주식 손절"],
                  "I_강제청산": ["반대매매", "담보비율", "담보유지비율", "미수금", "마진콜", "신용 반대매매", "미수 반대매매"],
                  "I_폭락확인": ["주식 폭락", "코스피 폭락", "증시 폭락", "서킷브레이커", "사이드카", "블랙먼데이", "주식 폭락 이유"],
                  "I_하락베팅": ["곱버스", "인버스", "KODEX 200선물인버스2X", "인버스 ETF", "공매도", "풋옵션"],
                  "I_신규진입": ["주식 계좌 개설", "증권 계좌 개설", "비대면 계좌개설", "주식 하는법", "주식 시작", "주식 초보", "주린이", "증권사 추천", "주식 사는법", "주식 어플"],
                  "I_빚투진입": ["빚투", "신용융자", "주식 담보 대출", "스탁론", "미수거래", "신용거래", "주식 대출", "마이너스통장 주식"],
                  "I_추격매수": ["급등주", "상한가", "테마주", "주식 추천", "종목 추천", "대장주", "레버리지 ETF", "KODEX 레버리지", "오늘의 급등주", "상한가 종목"],
                  "I_수익실현": ["주식 양도세", "주식 세금", "익절", "주식 수익 인증", "주식 매도 타이밍", "주식 수익 세금"],
                  "I_포기이탈": ["주식 접는법", "주식 계좌 해지", "증권 계좌 해지", "주식 망함", "주식 그만", "주식 탈출", "주식 후회"],
                  "I_리딩방": ["리딩방", "주식 리딩방", "주식 단톡방", "무료 종목 추천", "주식 카톡방", "주식 문자"],
                  "I_전망탐색": ["코스피 전망", "증시 전망", "주식 전망", "삼성전자 주가 전망", "내일 증시", "주식 시황"],
                  "I_안전자산": ["예금 금리", "적금 추천", "파킹통장", "금 투자", "달러 투자", "채권 투자", "금값", "정기예금"],
                  "I_저가매수": ["저점 매수", "줍줍", "주식 바닥", "저평가 주식", "배당주", "분할매수"],
                  # 고점 관련 묶음: 꼭대기 근처에서 사람들이 무엇을 찾는지 (고점 걱정·버블·과열·팔 시점·늦은 낙관·신고가·대비)
                  "P_고점걱정": ["주식 고점", "코스피 고점", "증시 고점", "주식 꼭지", "고점 신호", "주식 조정", "증시 조정", "코스피 조정"],
                  "P_버블": ["주식 버블", "증시 버블", "버블 붕괴", "거품 붕괴", "주식 거품", "AI 버블", "닷컴버블", "버블"],
                  "P_과열": ["증시 과열", "주식 과열", "코스피 과열", "빚투 경고", "주식 광풍", "주식 열풍", "과열 종목"],
                  "P_매도시점": ["주식 매도 타이밍", "주식 언제 팔까", "익절 타이밍", "주식 팔아야", "차익실현", "주식 현금화", "현금 비중", "익절"],
                  "P_늦은낙관": ["주식 지금 사도", "지금이라도 주식", "주식 늦었나", "삼성전자 지금 사도", "코스피 목표", "코스피 어디까지", "주식 더 오를까"],
                  "P_신고가": ["코스피 사상 최고", "코스피 신고가", "사상 최고치", "신고가 종목", "52주 신고가", "코스피 최고치"],
                  "P_하락대비": ["인버스 타이밍", "곱버스 타이밍", "하락장 대비", "주식 헤지", "풋옵션", "VIX", "공포지수"],
                  # 단기 급변 묶음(2026-12-05 범 제안): 하락 이유·조정·목표가·수급을 찾는 검색
                  "S_하락이유": ["주가 떨어지는 이유", "주식 떨어지는 이유", "주가 하락 이유", "코스피 하락 이유", "주식 하락", "코스피 하락", "증시 하락", "주식 급락"],
                  "S_조정": ["단기 조정", "조정장", "주식 조정", "증시 조정", "코스피 조정", "주식 고점", "코스피 고점", "고점"],
                  "S_목표가": ["목표가", "목표주가", "목표가 상향", "목표주가 상향", "코스피 목표", "삼성전자 목표가", "SK하이닉스 목표가"],
                  "S_수급매도": ["외국인 매도", "기관 매도", "외인 매도", "외국인 순매도", "기관 순매도", "외국인 이탈"],
                  "S_수급": ["외국인 순매수", "기관 순매수", "외국인 매수", "외인", "수급", "투자자별 매매동향"],
                  # 소비 묶음: 주가가 오르면 씀씀이 검색이 느는지(부의 효과) 보기 위한 것
                  "W_명품": ["명품", "샤넬", "에르메스", "루이비통", "롤렉스", "명품 시계", "명품 가방", "까르띠에", "오픈런"],
                  "W_해외여행": ["해외여행", "항공권", "유럽 여행", "하와이 여행", "몰디브", "비즈니스석", "해외 호텔", "미국 여행", "스위스 여행"],
                  "W_수입차": ["수입차", "벤츠", "BMW", "포르쉐", "제네시스", "벤츠 가격", "포르쉐 가격", "신차 가격", "전기차 가격"],
                  "W_고급외식레저": ["오마카세", "파인다이닝", "호캉스", "5성급 호텔", "골프장", "골프채", "위스키", "와인바"],
                  "W_부동산매수": ["아파트 매매", "청약", "분양", "아파트 갭투자", "주택담보대출", "아파트 시세"],
                  "W_퇴사파이어": ["퇴사", "파이어족", "조기 은퇴", "전업투자", "경제적 자유", "사직서"],
                  "W_절약": ["무지출", "짠테크", "알뜰폰", "가계부", "앱테크", "중고거래", "최저가"],
                  "W_돈걱정": ["대출 이자", "개인회생", "카드값", "소액대출", "비상금 대출", "연체", "생활비 대출"]}
        stock_groups = [(c, [f"{n} 주가", f"{n} 주식"]) for c, n in names.items()] if MODE == "search" else []
        groups = list(market.items()) + stock_groups
        if os.environ.get("HI_SEARCH_LIMIT"):
            groups = groups[: int(os.environ["HI_SEARCH_LIMIT"])]
        rows, fail, first_err = [], [], None
        for key, kws in groups:
            body = {"startDate": s0, "endDate": END, "timeUnit": "date", "keywordGroups": [{"groupName": key, "keywords": kws}]}
            ok = False
            for i in range(3):
                try:
                    r = requests.post(url, headers=hdr, json=body, timeout=30)
                    if r.status_code == 200:
                        for res in r.json().get("results", []):
                            rows += [(key, d["period"], d["ratio"]) for d in res.get("data", [])]
                        ok = True
                        break
                    first_err = first_err or f"HTTP {r.status_code}: {r.text[:200]}"
                    if r.status_code in (400, 401, 403):
                        break
                except Exception as e:  # noqa: BLE001
                    first_err = first_err or f"{type(e).__name__}: {str(e)[:150]}"
                time.sleep(1 + i)
            if not ok:
                fail.append(key)
                if len(fail) >= 5 and not rows:
                    raise RuntimeError(f"검색어 트렌드 호출 실패: {first_err}")
            time.sleep(0.15)
        df = pd.DataFrame(rows, columns=["key", "date", "ratio"])
        if not len(df):
            raise RuntimeError(f"no search data: {first_err}")
        save(df, "search_trend")
        return {"rows": len(df), "keys": int(df.key.nunique()), "from": df.date.min(), "to": df.date.max(), "failed": fail[:30], "first_error": first_err,
                "note": "키워드 묶음마다 따로 조회. ratio는 그 묶음의 기간 내 최댓값=100인 상댓값"}

    print(json.dumps({k: v.get("ok") for k, v in STATUS["sections"].items()}, ensure_ascii=False))
    sys.exit(0 if STATUS["sections"].get("search_trend", {}).get("ok") else 1)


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
