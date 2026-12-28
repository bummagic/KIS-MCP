/**
 * 금리 종합: get_interest_rates (조회 전용).
 *
 * 한투 `금리 종합(국내채권_금리)` FHPST07020000. 해외(미 국채 30년·10년·1년, 연방기금금리,
 * 일본 10년 등)와 국내(국고채 3년, 회사채 등) 금리를 한 번에 돌려준다.
 * 미 국채 10년물 코드는 Y0202.
 */

import { KIS } from "../kis/endpoints.js";
import type { KisClient } from "../kis/client.js";
import { parseNum } from "../utils/downsample.js";

export interface RateRow {
  code: string;
  name: string;
  rate: number;
  /** 전일 대비 (%p) */
  change: number | null;
  date: string | null;
}

export interface InterestRatesResult {
  overseas: RateRow[];
  domestic: RateRow[];
  us10y?: RateRow;
  fetchedAt: string;
  source: string;
}

interface RawRow {
  bcdt_code?: string;
  hts_kor_isnm?: string;
  bond_mnrt_prpr?: string;
  prdy_vrss_sign?: string;
  bond_mnrt_prdy_vrss?: string;
  stck_bsop_date?: string;
}

export function mapRows(rows: unknown): RateRow[] {
  if (!Array.isArray(rows)) return [];
  const out: RateRow[] = [];
  for (const r of rows as RawRow[]) {
    const rate = parseNum(r.bond_mnrt_prpr);
    if (!r.bcdt_code || !Number.isFinite(rate)) continue;
    let ch = parseNum(r.bond_mnrt_prdy_vrss);
    // 부호 5(하락)·4(하한)인데 양수로 오면 음수로 맞춘다
    if (Number.isFinite(ch) && (r.prdy_vrss_sign === "5" || r.prdy_vrss_sign === "4") && ch > 0) ch = -ch;
    const d = r.stck_bsop_date ?? "";
    out.push({
      code: r.bcdt_code,
      name: String(r.hts_kor_isnm ?? "").trim(),
      rate,
      change: Number.isFinite(ch) ? ch : null,
      date: /^\d{8}$/.test(d) ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}` : null,
    });
  }
  return out;
}

export async function getInterestRates(client: KisClient): Promise<InterestRatesResult> {
  const res = await client.get<unknown>({
    path: KIS.compInterest.path,
    trId: KIS.compInterest.trIdReal,
    query: {
      FID_COND_MRKT_DIV_CODE: "I",
      FID_COND_SCR_DIV_CODE: "20702",
      FID_DIV_CLS_CODE: "1",
      FID_DIV_CLS_CODE1: "",
    },
  });
  const r = res as unknown as { output1?: unknown; output2?: unknown };
  const overseas = mapRows(r.output1);
  const domestic = mapRows(r.output2);
  if (!overseas.length && !domestic.length) throw new Error("금리 종합 응답이 비어 있습니다");
  return {
    overseas,
    domestic,
    us10y: overseas.find((x) => x.code === "Y0202"),
    fetchedAt: new Date().toISOString(),
    source: "KIS 금리 종합 (FHPST07020000)",
  };
}
