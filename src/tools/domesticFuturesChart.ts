/**
 * 국내 지수선물 분봉 차트: get_domestic_futures_chart (조회 전용).
 *
 * 한투 `선물옵션 분봉조회` (FHKIF03020200). 가장 최근 세션(같은 영업일자) 하나의 분봉을
 * 역순 페이지네이션으로 모은 뒤 intervalMinutes로 집계한다.
 * 야간(CM)은 체결시간이 자정 이후 +24시간(예: 260000 = 익일 02:00)으로 오므로 실제 시각으로 바꾼다.
 * 근월물 코드는 get_domestic_futures의 탐색 결과를 그대로 쓴다.
 *
 * 주문·잔고 엔드포인트는 사용하지 않는다 (CLAUDE.md §1.3, §5.1).
 */

import { KIS } from "../kis/endpoints.js";
import type { KisClient } from "../kis/client.js";
import { downsample, parseNum } from "../utils/downsample.js";
import { getDomesticFutures, type FuturesProduct, type FuturesSession } from "./domesticFutures.js";

export interface GetDomesticFuturesChartInput {
  product?: FuturesProduct;
  session?: FuturesSession;
  intervalMinutes?: number;
  maxPoints?: number;
  code?: string;
}

export interface FuturesBar {
  /** 실제 KST 시각 "YYYY-MM-DD HH:MM" */
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface DomesticFuturesChartResult {
  product: FuturesProduct;
  session: "day" | "night";
  code: string;
  name: string;
  sessionDate: string;
  intervalMinutes: number;
  points: FuturesBar[];
  last?: number;
  change?: number;
  changeRate?: number;
  /** 등락 기준값(현재가 − 등락). 야간은 같은 날 주간 종가 */
  reference?: number;
  pages: number;
  fetchedAt: string;
  notes: string[];
}

interface MinuteRow {
  stck_bsop_date?: string;
  stck_cntg_hour?: string;
  futs_prpr?: string;
  futs_oprc?: string;
  futs_hgpr?: string;
  futs_lwpr?: string;
  cntg_vol?: string;
}

const VALID = [1, 3, 5, 10, 15, 30, 60];
const MAX_PAGES = 30;

interface Bar1 {
  date: string; // bsop date YYYYMMDD
  min: number; // 영업일 00:00부터 분 (야간 +24h 포함)
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export function toBar(r: MinuteRow): Bar1 | null {
  const d = r.stck_bsop_date ?? "";
  const h = r.stck_cntg_hour ?? "";
  if (!/^\d{8}$/.test(d) || !/^\d{6}$/.test(h)) return null;
  const close = parseNum(r.futs_prpr);
  if (!Number.isFinite(close) || close <= 0) return null;
  const o = parseNum(r.futs_oprc);
  const hi = parseNum(r.futs_hgpr);
  const lo = parseNum(r.futs_lwpr);
  const v = parseNum(r.cntg_vol);
  return {
    date: d,
    min: Number(h.slice(0, 2)) * 60 + Number(h.slice(2, 4)),
    open: Number.isFinite(o) && o > 0 ? o : close,
    high: Number.isFinite(hi) && hi > 0 ? hi : close,
    low: Number.isFinite(lo) && lo > 0 ? lo : close,
    close,
    volume: Number.isFinite(v) ? v : 0,
  };
}

/** 영업일자 + 분(+24h 가능) → 실제 KST "YYYY-MM-DD HH:MM" */
export function realTime(date: string, min: number): string {
  const t = Date.UTC(+date.slice(0, 4), +date.slice(4, 6) - 1, +date.slice(6, 8)) + min * 60000;
  return new Date(t).toISOString().slice(0, 16).replace("T", " ");
}

/** 1분봉(오름차순) → n분봉. 버킷 시작 시각으로 표기 */
export function aggregate(bars: Bar1[], n: number): FuturesBar[] {
  const out: FuturesBar[] = [];
  let cur: (Bar1 & { key: number }) | null = null;
  for (const b of bars) {
    const key = Math.floor(b.min / n) * n;
    if (cur && cur.key === key) {
      cur.high = Math.max(cur.high, b.high);
      cur.low = Math.min(cur.low, b.low);
      cur.close = b.close;
      cur.volume += b.volume;
    } else {
      if (cur) out.push(fin(cur));
      cur = { ...b, key };
    }
  }
  if (cur) out.push(fin(cur));
  return out;
  function fin(c: Bar1 & { key: number }): FuturesBar {
    return { date: realTime(c.date, c.key), open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume };
  }
}

/** 첫 조회 기준(영업일자, 시각). 야간 자정 이후는 전날 날짜 + 24시간 표기 */
export function startCursor(session: "day" | "night", now = new Date()): { date: string; hour: string } {
  const k = new Date(now.getTime() + 9 * 3600 * 1000);
  const ymd = (d: Date) => d.toISOString().slice(0, 10).replace(/-/g, "");
  const h = k.getUTCHours();
  const mmss = String(k.getUTCMinutes()).padStart(2, "0") + String(k.getUTCSeconds()).padStart(2, "0");
  if (session === "night") {
    if (h < 6) return { date: ymd(new Date(k.getTime() - 86400000)), hour: String(h + 24) + mmss };
    if (h < 18) return { date: ymd(new Date(k.getTime() - 86400000)), hour: "300000" };
    return { date: ymd(k), hour: String(h).padStart(2, "0") + mmss };
  }
  if (h < 8) return { date: ymd(new Date(k.getTime() - 86400000)), hour: "160000" };
  return { date: ymd(k), hour: h >= 16 ? "160000" : String(h).padStart(2, "0") + mmss };
}

export async function getDomesticFuturesChart(
  client: KisClient,
  input: GetDomesticFuturesChartInput = {},
): Promise<DomesticFuturesChartResult> {
  const iv = input.intervalMinutes ?? 5;
  if (!VALID.includes(iv)) throw new Error(`intervalMinutes는 ${VALID.join("/")} 중 하나여야 합니다: ${iv}`);
  const maxPoints = Math.min(Math.max(input.maxPoints ?? 300, 10), 1000);

  const q = await getDomesticFutures(client, { product: input.product, session: input.session, code: input.code });
  const mrkt = q.session === "night" ? "CM" : "F";

  const seen = new Map<string, Bar1>();
  let sessionDate = "";
  let { date, hour } = startCursor(q.session);
  let pages = 0;
  const notes: string[] = [];

  for (; pages < MAX_PAGES; ) {
    pages++;
    const res = await client.get<unknown>({
      path: KIS.domesticFuturesMinute.path,
      trId: KIS.domesticFuturesMinute.trIdReal,
      query: {
        fid_cond_mrkt_div_code: mrkt,
        fid_input_iscd: q.code,
        fid_hour_cls_code: "60",
        fid_pw_data_incu_yn: "Y",
        fid_fake_tick_incu_yn: "N",
        fid_input_date_1: date,
        fid_input_hour_1: hour,
      },
    });
    const rows = ((res as unknown as { output2?: MinuteRow[] }).output2 ?? []) as MinuteRow[];
    let added = 0;
    let oldest: MinuteRow | null = null;
    let crossed = false;
    for (const r of rows) {
      const b = toBar(r);
      if (!b) continue;
      if (!sessionDate) sessionDate = b.date;
      if (b.date !== sessionDate) {
        crossed = true;
        continue;
      }
      const k = `${b.date}${String(b.min).padStart(4, "0")}`;
      if (!seen.has(k)) {
        seen.set(k, b);
        added++;
      }
      oldest = r;
    }
    if (crossed || !added || !oldest) break;
    date = oldest.stck_bsop_date ?? "";
    hour = oldest.stck_cntg_hour ?? "";
  }
  if (pages >= MAX_PAGES) notes.push(`페이지 상한(${MAX_PAGES}회)에 도달해 세션 앞부분이 빠졌을 수 있습니다.`);

  const bars = [...seen.values()].sort((a, b) => a.min - b.min);
  if (!bars.length) {
    throw new Error(`${q.name} ${q.session === "night" ? "야간" : "주간"} 분봉 데이터가 비어 있습니다 (코드 ${q.code}).`);
  }
  const points = downsample(aggregate(bars, iv), maxPoints);
  const reference =
    typeof q.change === "number" ? Math.round((q.price - q.change) * 100) / 100 : undefined;

  notes.push(
    q.session === "night"
      ? "KRX 야간선물 분봉. 시각은 실제 KST(자정 이후는 다음 날 날짜). 야간장 평일 18:00~익일 06:00."
      : "지수선물 주간 분봉. 정규장 08:45~15:45 (KST).",
    "가장 최근 세션 하나만 담는다. 장이 닫힌 시간에는 직전 세션이다.",
  );

  return {
    product: q.product,
    session: q.session,
    code: q.code,
    name: q.name,
    sessionDate: `${sessionDate.slice(0, 4)}-${sessionDate.slice(4, 6)}-${sessionDate.slice(6, 8)}`,
    intervalMinutes: iv,
    points,
    last: q.price,
    change: q.change,
    changeRate: q.changeRate,
    reference,
    pages,
    fetchedAt: new Date().toISOString(),
    notes,
  };
}
