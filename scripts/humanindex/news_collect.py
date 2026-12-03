"""빅카인즈(BIG KINDS) 주간 기사 수 수집 — 인간지표 '뉴스 기사량' 시험용.

조회만 한다. 공개 검색 화면이 쓰는 검색 요청(로그인 불필요)으로 주간 기사 건수(totalCount)만 받는다.
서버 부담을 줄이려고 한 번에 한 요청, 요청 사이 HI_GAP초(기본 1.5초) 쉰다.
이미 받은 값(out/news_raw.csv, 시작 시 태그에서 받아 옴)은 건너뛰어 이어서 받는다.
"""
import csv, json, os, sys, time, datetime as dt, subprocess
import requests

KW = {
    'base': '(코스피 OR 증시)',
    'fear': '(코스피 OR 증시) AND (폭락 OR 급락)',
    'panic': '(코스피 OR 증시) AND (공포 OR 패닉 OR 투매)',
    'forced': '반대매매',
    'high': '(코스피 OR 증시) AND (사상최고 OR "사상 최고" OR 최고치 OR 신고가)',
    'debt': '(빚투 OR 신용융자 OR 영끌)',
    'bubble': '(코스피 OR 증시) AND (거품 OR 과열 OR 버블)',
}
OUT = 'out/news_raw.csv'
GAP = float(os.environ.get('HI_GAP', '1.5'))
DEADLINE = time.time() + float(os.environ.get('HI_MAXSEC', '19000'))
START = os.environ.get('HI_START', '2016-01-04')
URL = 'https://www.bigkinds.or.kr/api/news/search.do'

def weeks():
    d = dt.date.fromisoformat(START); today = dt.date.today()
    while d <= today:
        yield d, d + dt.timedelta(days=6); d += dt.timedelta(days=7)

def body(q, s, e):
    return {"indexName": "news", "searchKey": q, "searchKeys": [{}], "byLine": "", "searchFilterType": "1",
            "searchScopeType": "1", "searchSortType": "date", "sortMethod": "date", "mainTodayPersonYn": "",
            "startDate": s, "endDate": e, "newsIds": [], "categoryCodes": [], "providerCodes": [], "incidentCodes": [],
            "networkNodeType": "", "topicOrigin": "", "dateCodes": [], "editorialIs": False, "startNo": 1,
            "resultNumber": 1, "isTmUsable": False, "isNotTmUsable": False}

def main():
    os.makedirs('out', exist_ok=True)
    have = {}
    if os.path.exists(OUT):
        for r in csv.DictReader(open(OUT, encoding='utf-8')):
            have[(r['week'], r['key'])] = r['count']
    s = requests.Session()
    s.headers.update({'User-Agent': 'Mozilla/5.0', 'Referer': 'https://www.bigkinds.or.kr/v2/news/index.do',
                      'X-Requested-With': 'XMLHttpRequest', 'Content-Type': 'application/json;charset=UTF-8'})
    try:
        s.get('https://www.bigkinds.or.kr/v2/news/index.do', timeout=30)
    except Exception as e:
        print('first page failed', e)
    f = open(OUT, 'a', newline='', encoding='utf-8'); w = csv.writer(f)
    if not have: w.writerow(['week', 'key', 'count'])
    n = fails = 0; this_week = dt.date.today() - dt.timedelta(days=dt.date.today().weekday())
    for a, b in weeks():
        for k, q in KW.items():
            key = (a.isoformat(), k)
            if key in have and a < this_week - dt.timedelta(days=7): continue
            if time.time() > DEADLINE: print('deadline'); f.close(); return
            for t in range(4):
                try:
                    r = s.post(URL, data=json.dumps(body(q, a.isoformat(), b.isoformat()), ensure_ascii=False).encode('utf-8'), timeout=40)
                    j = r.json(); c = int(j['totalCount']); break
                except Exception as e:
                    fails += 1; print('fail', key, getattr(r, 'status_code', None) if 'r' in dir() else None, str(e)[:120]); time.sleep(10 * (t + 1))
            else:
                if fails > 40: print('too many failures, stop'); f.close(); sys.exit(1)
                continue
            w.writerow([a.isoformat(), k, c]); n += 1
            if n % 50 == 0: f.flush(); print(n, key, c, flush=True)
            time.sleep(GAP)
    f.close(); print('done', n)

if __name__ == '__main__':
    main()
