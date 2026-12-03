"""금융투자협회 FreeSIS 일별 증시자금·신용공여 수집 (조회 전용).

증시자금추이(STATSCU0100000060BO): 투자자예탁금, 위탁매매 미수금, 실제 반대매매금액(백만원).
신용공여 잔고 추이(STATSCU0100000070BO): 신용거래융자 전체(백만원).
결과: out/kofia_daily.csv (date,deposit,misu,forced,credit). 기존 파일(태그)에 이어 붙임.
"""
import csv, json, os, sys, datetime as dt
import requests

URL = "https://freesis.kofia.or.kr/meta/getMetaDataList.do"
OUT = "out/kofia_daily.csv"


def fetch(obj, s, e):
    body = {"dmSearch": {"tmpV40": "1000000", "tmpV41": "1", "tmpV1": "D", "tmpV45": s, "tmpV46": e, "OBJ_NM": obj}}
    r = requests.post(URL, json=body, timeout=60, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://freesis.kofia.or.kr/"})
    r.raise_for_status()
    return r.json().get("ds1", [])


def main():
    start = os.environ.get("HI_KOFIA_START", "")
    rows = {}
    if os.path.exists(OUT):
        for r in csv.DictReader(open(OUT)):
            rows[r["date"]] = r
    if not start:
        start = (max(rows) if rows else "20140101").replace("-", "")
        start = (dt.datetime.strptime(start, "%Y%m%d") - dt.timedelta(days=14)).strftime("%Y%m%d")
    end = dt.date.today().strftime("%Y%m%d")
    y0 = int(start[:4])
    for y in range(y0, int(end[:4]) + 1):
        s = max(start, f"{y}0101"); e = min(end, f"{y}1231")
        a = fetch("STATSCU0100000060BO", s, e)
        b = fetch("STATSCU0100000070BO", s, e)
        cr = {x["TMPV1"]: x.get("TMPV2") for x in b}
        for x in a:
            d = x["TMPV1"]; d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            rows[d] = {"date": d, "deposit": x.get("TMPV2"), "misu": x.get("TMPV5"), "forced": x.get("TMPV6"), "credit": cr.get(x["TMPV1"])}
        print(y, len(a), len(b), flush=True)
    os.makedirs("out", exist_ok=True)
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "deposit", "misu", "forced", "credit"])
        w.writeheader()
        for d in sorted(rows):
            w.writerow(rows[d])
    print("rows", len(rows), "last", max(rows))


if __name__ == "__main__":
    main()
