"""kofia_browser.js 결과(CSV 줄)를 kofia_daily_pct.csv에 합친다. 같은 날짜는 새 값으로 바꾼다.
사용: python kofia_merge.py < lines.txt"""
import csv, os, re, sys
P = os.path.join(os.path.dirname(__file__), "kofia_daily_pct.csv")
rows = {r["date"]: r for r in csv.DictReader(open(P))}
n = 0
for line in sys.stdin.read().split("\n"):
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2}),(\d{0,2}),(\d{0,2}),(\d{0,2})", line.strip())
    if not m:
        continue
    d, a, b, c = m.groups()
    if not (a and b and c):
        continue
    rows[d] = {"date": d, "frc": a, "crl": b, "cgs": c}; n += 1
if n == 0:
    sys.exit("유효한 줄이 없습니다")
with open(P, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["date", "frc", "crl", "cgs"]); w.writeheader()
    for d in sorted(rows):
        w.writerow(rows[d])
print("merged", n, "last", max(rows))
