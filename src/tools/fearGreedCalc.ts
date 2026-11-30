/**
 * 공포·탐욕 지수 자체 계산: get_fear_greed_calc (조회 전용).
 *
 * CNN이 공개한 산출 방식(7개 지표가 평소 대비 얼마나 벗어났는지를 같은 비중으로 합산, 0~100)을
 * KIS로 받을 수 있는 자료로 재현한다. CNN 수치가 아니라 같은 방식의 자체 계산값이다.
 *
 * 사용 지표 (5/7, 일부는 대리지표):
 *  1 시장 모멘텀   : S&P500(SPY) 종가 ÷ 125일 평균 - 1                     (CNN과 같음)
 *  2 시장 변동성   : -(VIX ÷ 50일 평균 - 1)                                  (CNN과 같음)
 *  3 안전자산 수요 : SPY 20일 수익률 - 미 국채(IEF) 20일 수익률              (CNN과 같음, 국채는 ETF)
 *  4 정크본드 수요 : 하이일드(HYG) 20일 수익률 - 투자등급(LQD) 20일 수익률   (대리지표: 금리차 대신 ETF 수익률 차)
 *  5 주가 폭       : 동일가중(RSP) ÷ 시총가중(SPY) 비율의 20일 변화          (대리지표: 거래량 맥클렐런 대신)
 * 제외: 52주 신고가·신저가 수(주가 강도), 풋·콜 비율 — 자료 없음.
 *
 * 각 지표의 오늘 값이 최근 1년 분포에서 몇 표준편차 떨어졌는지(z)를 정규분포 누적확률로 0~100 변환 후 평균.
 */

import type { KisClient } from "../kis/client.js";
import { getOverseasStockChart } from "./overseasStock.js";
import { getIndexChart } from "./marketIndex.js";
import type { ChartPoint } from "./chart.js";

const KV_KEY = "fg:calc:v1";
const TTL_SEC = 600;
const WINDOW = 250;

export interface FgComponent {
  key: string;
  name: string;
  basis: string;
  value: number | null;
  score: number | null;
}

export interface FearGreedCalc {
  score: number | null;
  rating: string;
  asOf: string;
  components: FgComponent[];
  history: { previousClose: number | null; week1: number | null; month1: number | null };
  method: string;
  excluded: string[];
  computedAt: string;
}

/** 표준정규 누적분포 (Abramowitz-Stegun 7.1.26) */
export function normCdf(z: number): number {
  const t = 1 / (1 + 0.3275911 * Math.abs(z) / Math.SQRT2);
  const y =
    1 -
    ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) *
      t *
      Math.exp(-(z * z) / 2);
  return z >= 0 ? (1 + y) / 2 : (1 - y) / 2;
}

export function bandKo(v: number): string {
  if (v < 25) return "극단적 공포";
  if (v < 45) return "공포";
  if (v <= 55) return "중립";
  if (v <= 75) return "탐욕";
  return "극단적 탐욕";
}

/** series[end]를 그 직전 WINDOW개(자신 포함) 분포에서 점수화 */
export function scoreAt(series: (number | null)[], end: number): number | null {
  const x = series[end];
  if (x == null || !Number.isFinite(x)) return null;
  const vals: number[] = [];
  for (let i = Math.max(0, end - WINDOW + 1); i <= end; i++) {
    const v = series[i];
    if (v != null && Number.isFinite(v)) vals.push(v);
  }
  if (vals.length < 40) return null;
  const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
  const sd = Math.sqrt(vals.reduce((a, b) => a + (b - mean) ** 2, 0) / (vals.length - 1));
  if (!(sd > 0)) return null;
  return Math.round(normCdf((x - mean) / sd) * 1000) / 10;
}

const sma = (a: number[], n: number, i: number): number | null => {
  if (i < n - 1) return null;
  let s = 0;
  for (let k = i - n + 1; k <= i; k++) s += a[k];
  return s / n;
};
const ret = (a: number[], n: number, i: number): number | null => (i >= n ? a[i] / a[i - n] - 1 : null);

function alignTo(dates: string[], pts: ChartPoint[]): (number | null)[] {
  const m = new Map(pts.map((p) => [p.date.slice(0, 10), p.close]));
  let last: number | null = null;
  return dates.map((d) => {
    const v = m.get(d);
    if (typeof v === "number" && v > 0) last = v;
    return last;
  });
}

export interface FgInput {
  spy: ChartPoint[];
  ief: ChartPoint[];
  hyg: ChartPoint[];
  lqd: ChartPoint[];
  rsp: ChartPoint[];
  vix: ChartPoint[];
}

export function computeFearGreed(d: FgInput): Omit<FearGreedCalc, "computedAt"> {
  const spyPts = d.spy.filter((p) => p.close > 0).sort((a, b) => a.date.localeCompare(b.date));
  const dates = spyPts.map((p) => p.date.slice(0, 10));
  const spy = spyPts.map((p) => p.close);
  const ief = alignTo(dates, d.ief);
  const hyg = alignTo(dates, d.hyg);
  const lqd = alignTo(dates, d.lqd);
  const rsp = alignTo(dates, d.rsp);
  const vix = alignTo(dates, d.vix);
  const n = dates.length;

  const mom: (number | null)[] = [];
  const safe: (number | null)[] = [];
  const junk: (number | null)[] = [];
  const breadth: (number | null)[] = [];
  const vol: (number | null)[] = [];
  const vixArr: number[] = [];
  const vixIdx: number[] = [];
  for (let i = 0; i < n; i++) {
    const m125 = sma(spy, 125, i);
    mom.push(m125 ? spy[i] / m125 - 1 : null);
    const s20 = ret(spy, 20, i);
    const b = i >= 20 && ief[i] && ief[i - 20] ? (ief[i] as number) / (ief[i - 20] as number) - 1 : null;
    safe.push(s20 != null && b != null ? s20 - b : null);
    const h = i >= 20 && hyg[i] && hyg[i - 20] ? (hyg[i] as number) / (hyg[i - 20] as number) - 1 : null;
    const l = i >= 20 && lqd[i] && lqd[i - 20] ? (lqd[i] as number) / (lqd[i - 20] as number) - 1 : null;
    junk.push(h != null && l != null ? h - l : null);
    const r0 = rsp[i] ? (rsp[i] as number) / spy[i] : null;
    const r20 = i >= 20 && rsp[i - 20] ? (rsp[i - 20] as number) / spy[i - 20] : null;
    breadth.push(r0 != null && r20 != null ? r0 / r20 - 1 : null);
    if (vix[i] != null) {
      vixArr.push(vix[i] as number);
      vixIdx.push(i);
    }
    vol.push(null);
  }
  // VIX는 KIS 일봉이 약 100개뿐이라 있는 구간에서만 계산
  for (let k = 0; k < vixArr.length; k++) {
    const m50 = sma(vixArr, 50, k);
    if (m50) vol[vixIdx[k]] = -(vixArr[k] / m50 - 1);
  }

  const defs: [string, string, string, (number | null)[]][] = [
    ["momentum", "시장 모멘텀", "S&P500(SPY) ÷ 125일 평균", mom],
    ["volatility", "시장 변동성", "VIX ÷ 50일 평균 (높을수록 공포)", vol],
    ["safe_haven", "안전자산 수요", "SPY − 미 국채(IEF) 20일 수익률 차", safe],
    ["junk_bond", "정크본드 수요", "하이일드(HYG) − 투자등급(LQD) 20일 수익률 차 (대리지표)", junk],
    ["breadth", "주가 폭", "동일가중(RSP) ÷ 시총가중(SPY) 20일 변화 (대리지표)", breadth],
  ];
  const indexAt = (end: number): number | null => {
    const sc = defs.map((x) => scoreAt(x[3], end)).filter((v): v is number => v != null);
    return sc.length >= 3 ? Math.round((sc.reduce((a, b) => a + b, 0) / sc.length) * 10) / 10 : null;
  };
  const last = n - 1;
  const components = defs.map(([key, name, basis, s]) => ({
    key,
    name,
    basis,
    value: s[last] == null ? null : Math.round((s[last] as number) * 10000) / 100,
    score: scoreAt(s, last),
  }));
  const score = indexAt(last);
  return {
    score,
    rating: score == null ? "자료 부족" : bandKo(score),
    asOf: dates[last] ?? "",
    components,
    history: {
      previousClose: n > 1 ? indexAt(last - 1) : null,
      week1: n > 5 ? indexAt(last - 5) : null,
      month1: n > 21 ? indexAt(last - 21) : null,
    },
    method:
      "CNN 공포·탐욕 지수의 공개 산출 방식(지표별로 평소 대비 벗어난 정도를 0~100으로 환산해 같은 비중 평균)을 KIS 자료로 재현. 최근 1년 분포 기준 표준점수→정규분포 누적확률. value는 지표 원값(%).",
    excluded: ["주가 강도(뉴욕증권거래소 52주 신고가·신저가 수)", "풋·콜 옵션 비율"],
  };
}

function ymd(d: Date): string {
  return d.toISOString().slice(0, 10).replace(/-/g, "");
}

export interface FgRaw {
  dates: string[];
  spy: number[];
  ief: (number | null)[];
  hyg: (number | null)[];
  lqd: (number | null)[];
  rsp: (number | null)[];
  vix: (number | null)[];
}

/** 보정(캘리브레이션)용 원자료: SPY 거래일 기준으로 맞춘 종가 */
export async function getFearGreedRaw(client: KisClient): Promise<FgRaw> {
  const d = await fetchInputs(client);
  const spyPts = d.spy.filter((p) => p.close > 0).sort((a, b) => a.date.localeCompare(b.date));
  const dates = spyPts.map((p) => p.date.slice(0, 10));
  const r4 = (v: number | null) => (v == null ? null : Math.round(v * 10000) / 10000);
  return {
    dates,
    spy: spyPts.map((p) => Math.round(p.close * 10000) / 10000),
    ief: alignTo(dates, d.ief).map(r4),
    hyg: alignTo(dates, d.hyg).map(r4),
    lqd: alignTo(dates, d.lqd).map(r4),
    rsp: alignTo(dates, d.rsp).map(r4),
    vix: alignTo(dates, d.vix).map(r4),
  };
}

async function fetchInputs(client: KisClient): Promise<FgInput> {
  const end = new Date(Date.now() + 9 * 3600 * 1000);
  const start = new Date(end.getTime() - 760 * 86400 * 1000);
  const rng = { startDate: ymd(start), endDate: ymd(end), maxPoints: 2000 };
  const chart = (market: "AMS" | "NAS", symbol: string) =>
    getOverseasStockChart(client, { market, symbol, period: "day", ...rng }).then((r) => r.points as ChartPoint[]);
  const [spy, ief, hyg, lqd, rsp, vixRes] = await Promise.all([
    chart("AMS", "SPY"),
    chart("NAS", "IEF"),
    chart("AMS", "HYG"),
    chart("AMS", "LQD"),
    chart("AMS", "RSP"),
    getIndexChart(client, { symbol: "VIX", period: "6M" }),
  ]);
  return { spy, ief, hyg, lqd, rsp, vix: vixRes.points as ChartPoint[] };
}

export async function getFearGreedCalc(client: KisClient, kv: KVNamespace): Promise<FearGreedCalc> {
  try {
    const hit = await kv.get(KV_KEY, "json");
    if (hit) return hit as FearGreedCalc;
  } catch {
    /* 캐시 실패는 무시 */
  }
  const inputs = await fetchInputs(client);
  const out: FearGreedCalc = {
    ...computeFearGreed(inputs),
    computedAt: new Date().toISOString(),
  };
  try {
    await kv.put(KV_KEY, JSON.stringify(out), { expirationTtl: TTL_SEC });
  } catch {
    /* 무시 */
  }
  return out;
}
