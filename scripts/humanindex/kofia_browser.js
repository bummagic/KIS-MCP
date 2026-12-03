// 금융투자협회 FreeSIS 페이지(https://freesis.kofia.or.kr/...)를 연 브라우저 탭에서 실행한다. 조회 전용.
// 최근 약 2년치 일별 예탁금·반대매매·신용융자를 받아, 계기판과 같은 방식의 백분위(0~99)를 계산하고
// 최근 15영업일을 "date,frc,crl,cgs" CSV 줄로 돌려준다.
(async () => {
  const ymd = d => d.toISOString().slice(0, 10).replace(/-/g, '');
  const end = new Date(), start = new Date(); start.setDate(start.getDate() - 760);
  const f = async o => { const r = await fetch('/meta/getMetaDataList.do', { method: 'POST', headers: { 'Content-Type': 'application/json; charset=UTF-8' }, body: JSON.stringify({ dmSearch: { tmpV40: '1000000', tmpV41: '1', tmpV1: 'D', tmpV45: ymd(start), tmpV46: ymd(end), OBJ_NM: o } }) }); return (await r.json()).ds1 || []; };
  const A = await f('STATSCU0100000060BO'), B = await f('STATSCU0100000070BO');
  const cr = {}; B.forEach(x => cr[x.TMPV1] = x.TMPV2);
  const R = A.map(x => ({ d: x.TMPV1, dep: x.TMPV2, fo: x.TMPV6, cr: cr[x.TMPV1] })).filter(r => r.cr != null && r.fo != null).sort((a, b) => a.d < b.d ? -1 : 1);
  const pct = (arr, win, minp) => arr.map((v, i) => { if (v == null || !isFinite(v)) return null; const h = []; for (let j = Math.max(0, i - win); j < i; j++) { const x = arr[j]; if (x != null && isFinite(x)) h.push(x); } if (h.length < minp) return null; let lt = 0, eq = 0; h.forEach(x => { if (x < v) lt++; else if (x === v) eq++; }); return 100 * (lt + eq / 2) / h.length; });
  const fo5 = R.map((r, i) => i < 4 ? null : R.slice(i - 4, i + 1).reduce((s, x) => s + x.fo, 0));
  const ratio = R.map(r => r.cr / r.dep), cg = R.map((r, i) => i < 65 ? null : r.cr / R[i - 65].cr - 1);
  const pf = pct(fo5, 250, 120), pr = pct(ratio, 250, 120), pc = pct(cg, 250, 120);
  const c = v => v == null || !isFinite(v) ? '' : String(Math.min(99, Math.round(v)));
  const out = [];
  for (let i = Math.max(0, R.length - 15); i < R.length; i++) { const d = R[i].d; out.push(`${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)},${c(pf[i])},${pr[i] == null ? '' : c(100 - pr[i])},${pc[i] == null ? '' : c(100 - pc[i])}`); }
  return out.join('\n');
})()
