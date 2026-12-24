"""한국경제 검색 일별 기사 수 갱신 — 인간지표 '기사 건수' 재료(news.json).

조회만 한다. search.hankyung.com 공개 검색 화면(자체 기사만, hk_only=y)에서
하루 단위 건수만 읽는다. 검색어: '증시 폭락'(crash), '금리 급등'(rate).
원자료(36진수 1자리/일, d0부터)는 out/news_daily.json, 계기판용 값은 out/news.json.
news.json: c = 증시 폭락 28일 합의 최근 1년(365일) 중 위치, r = 금리 급등 7일 합의 위치. lag 1(전날까지).
"""
import json, os, re, sys, time, datetime as dt
import requests

Q = {'crash': '증시 폭락', 'rate': '금리 급등'}
URL = 'https://search.hankyung.com/search/news'
GAP = float(os.environ.get('HI_GAP', '1.5'))
MAXDAYS = int(os.environ.get('HI_MAXDAYS', '120'))
KST = dt.timezone(dt.timedelta(hours=9))
B36 = '0123456789abcdefghijklmnopqrstuvwxyz'

def enc(v): return B36[min(35, max(0, v))]

def count(s, q, d):
    ds = d.strftime('%Y.%m.%d')
    p = {'query': q, 'sort': 'DATE/DESC,RANK/DESC', 'period': 'DATE', 'area': 'ALL',
         'sdate': ds, 'edate': ds, 'exact': '', 'include': '', 'except': '', 'hk_only': 'y'}
    for a in range(3):
        try:
            r = s.get(URL, params=p, timeout=20)
            if r.status_code == 200:
                t = r.text
                m = re.search(r'/\s*([\d,]+)\s*건', t)
                if m: return int(m.group(1).replace(',', ''))
                if '검색결과가 없습니다' in t: return 0
                print('parse fail', q, ds, len(t), file=sys.stderr)
            else:
                print('http', r.status_code, q, ds, file=sys.stderr)
        except Exception as e:
            print('err', q, ds, e, file=sys.stderr)
        time.sleep(5 * (a + 1))
    return None

def roll(v, w):
    o, s = [], 0
    for k, x in enumerate(v):
        s += x
        if k >= w: s -= v[k - w]
        o.append(s if k + 1 >= w else None)
    return o

def pct(v, w):
    s = roll(v, w); out = []
    for k in range(len(v)):
        if s[k] is None or k < 365 + w: out.append(None); continue
        win = [x for x in s[k - 365:k] if x is not None]
        out.append(round(100 * (sum(x < s[k] for x in win) + 0.5 * sum(x == s[k] for x in win)) / len(win)))
    return out

def load_base(args):
    """원자료: --base(계기판에 게시된 news.json, raw 포함) > out/news_daily.json > 저장소 seed."""
    if args.base:
        b = json.load(open(args.base, encoding='utf-8'))
        if isinstance(b.get('raw'), dict) and all(k in b['raw'] for k in Q):
            return {'d0': b['d0'], 'note': b['raw'].get('note', ''), **{k: b['raw'][k] for k in Q}}
    if os.path.exists('out/news_daily.json'):
        return json.load(open('out/news_daily.json', encoding='utf-8'))
    here = os.path.dirname(os.path.abspath(__file__))
    return json.load(open(os.path.join(here, 'news_daily_seed.json'), encoding='utf-8'))

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', help='게시된 news.json(raw 포함). 없으면 seed')
    ap.add_argument('--counts', help='{"YYYY-MM-DD":{"crash":n,"rate":n}} — 직접 받은 건수(요청 안 함)')
    ap.add_argument('--out', default='out/news.json')
    args = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    os.makedirs('out', exist_ok=True)
    H = load_base(args)
    given = json.load(open(args.counts, encoding='utf-8')) if args.counts else None
    d0 = dt.date.fromisoformat(H['d0'])
    cur = {k: list(H[k]) for k in Q}
    n = min(len(cur[k]) for k in Q)
    for k in Q: cur[k] = cur[k][:n]
    last = dt.datetime.now(KST).date() - dt.timedelta(days=1)   # 어제까지(오늘은 아직 덜 끝남)
    s = requests.Session()
    s.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
                      'Accept-Language': 'ko-KR,ko;q=0.9'})
    added = 0
    while d0 + dt.timedelta(days=n) <= last and added < MAXDAYS:
        d = d0 + dt.timedelta(days=n)
        got = {}
        if given is not None:
            g = given.get(d.isoformat()) or {}
            for k in Q:
                v = g.get(k)
                if not isinstance(v, int) or v < 0 or v > 35: break
                got[k] = v
        else:
          for k, q in Q.items():
            c = count(s, q, d); time.sleep(GAP)
            if c is None: break
            got[k] = c
        if len(got) < len(Q):
            print('stop at', d, '(요청 실패)', file=sys.stderr); break
        for k in Q: cur[k].append(enc(got[k]))
        n += 1; added += 1
        print(d, got)
    # 검증: 최근 30일 중 0이 아닌 날이 하나도 없으면(막힘 의심) 실패 처리
    if added and all(c == '0' for k in Q for c in cur[k][-min(added, 30):]) and added >= 10:
        print('모든 새 값이 0 — 막힘 의심, 저장 안 함', file=sys.stderr); sys.exit(2)
    note = H.get('note', '') if 'note' in H else ''
    out = {'d0': H['d0'], 'n': n, 'note': note, **{k: ''.join(cur[k]) for k in Q}}
    json.dump(out, open('out/news_daily.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    dc = [int(x, 36) for x in cur['crash']]; dr = [int(x, 36) for x in cur['rate']]
    asof = (d0 + dt.timedelta(days=n - 1)).isoformat()   # 마지막 자료 날짜
    news = {'d0': H['d0'], 'lag': 1, 'asof': asof,
            'src': '한국경제 검색 일별 건수: 증시 폭락(28일 합), 금리 급등(7일 합)의 최근 1년 중 위치. 전날까지 반영',
            'c': pct(dc, 28), 'r': pct(dr, 7),
            'raw': {'note': out['note'], **{k: out[k] for k in Q}}}
    json.dump(news, open(args.out, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(json.dumps({'added': added, 'asof': asof, 'n': n}))

if __name__ == '__main__':
    main()
