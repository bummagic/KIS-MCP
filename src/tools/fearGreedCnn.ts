/**
 * CNN 공포·탐욕 지수 발표치 조회: get_fear_greed_cnn (조회 전용).
 *
 * 1순위: 공개 JSON 피드 chirag127/fear-greed-index-api (GitHub Actions가 CNN 값을 1시간마다 수집,
 *        MIT, 키 불필요). CNN 일별 점수 약 1년치가 들어 있어 전일·1주·1개월·1년 전 값을 계산한다.
 * 2순위: oanor 중계 API (비밀값 OANOR_KEY가 있고 1순위가 실패했을 때만).
 * 결과는 KV에 10분 캐시한다(OANOR_TTL_SEC로 조정 가능, 최소 5분). 외부 주소는 고정값만 쓴다.
 */

const FEED_URL =
  "https://raw.githubusercontent.com/chirag127/fear-greed-index-api/main/data/series/cnn-fng.json";
const OANOR_URL = "https://api.oanor.com/stockfeargreed-api/v1/index";
const KV_KEY = "fg:cnn:v2";
const DEFAULT_TTL_SEC = 600;

export interface FearGreedCnn {
  score: number;
  rating: string;
  /** CNN 점수의 거래일 (YYYY-MM-DD) */
  date: string | null;
  /** 피드가 CNN 값을 마지막으로 수집한 시각 (UTC ISO) */
  updated: string | null;
  previousClose: number | null;
  week1: number | null;
  month1: number | null;
  year1: number | null;
  source: string;
  fetchedAt: string;
  cached: boolean;
}

const num = (v: unknown): number | null =>
  typeof v === "number" && Number.isFinite(v) ? Math.round(v * 10) / 10 : null;

/** CNN 등급 구간: 0~25 극단적 공포, 25~45 공포, 45~55 중립, 55~75 탐욕, 75~100 극단적 탐욕 */
export function ratingOf(score: number): string {
  if (score < 25) return "extreme fear";
  if (score < 45) return "fear";
  if (score <= 55) return "neutral";
  if (score <= 75) return "greed";
  return "extreme greed";
}

/** 기준일에서 days일 전 이하인 가장 최근 점 */
function valueBefore(points: [string, number][], last: string, days: number): number | null {
  const limit = Date.parse(last) - days * 86400000;
  for (let i = points.length - 1; i >= 0; i--) {
    if (Date.parse(points[i][0]) <= limit) return num(points[i][1]);
  }
  return null;
}

export function parseFeed(body: unknown, fetchedAt: string): FearGreedCnn {
  const b = body as { updated?: unknown; points?: unknown } | null;
  const pts = (Array.isArray(b?.points) ? b!.points : [])
    .filter(
      (p): p is [string, number] =>
        Array.isArray(p) && typeof p[0] === "string" && /^\d{4}-\d{2}-\d{2}$/.test(p[0]) && typeof p[1] === "number",
    )
    .sort((x, y) => (x[0] < y[0] ? -1 : 1));
  if (!pts.length) throw new Error("CNN 공포·탐욕 피드에 점수가 없습니다");
  const [date, raw] = pts[pts.length - 1];
  const score = num(raw)!;
  return {
    score,
    rating: ratingOf(score),
    date,
    updated: typeof b?.updated === "string" ? b.updated : null,
    previousClose: pts.length > 1 ? num(pts[pts.length - 2][1]) : null,
    week1: valueBefore(pts, date, 7),
    month1: valueBefore(pts, date, 30),
    year1: valueBefore(pts, date, 365),
    source: "CNN Business (공개 피드 chirag127/fear-greed-index-api, 1시간마다 수집)",
    fetchedAt,
    cached: false,
  };
}

export function parseOanor(body: unknown, fetchedAt: string): FearGreedCnn {
  const d = (body as { data?: Record<string, unknown> } | null)?.data;
  const score = num(d?.score);
  if (!d || score == null) throw new Error("CNN 공포·탐욕 응답에서 점수를 찾지 못했습니다");
  const updated = typeof d.updated === "string" ? d.updated : null;
  return {
    score,
    rating: String(d.rating ?? ratingOf(score)),
    date: updated ? updated.slice(0, 10) : null,
    updated,
    previousClose: num(d.previous_close),
    week1: num(d.week_ago),
    month1: num(d.month_ago),
    year1: num(d.year_ago),
    source: "CNN Business (oanor 중계)",
    fetchedAt,
    cached: false,
  };
}

async function fromFeed(fetchImpl: typeof fetch): Promise<FearGreedCnn> {
  const res = await fetchImpl(FEED_URL, { headers: { accept: "application/json" }, signal: AbortSignal.timeout(15000) });
  if (!res.ok) throw new Error(`CNN 공개 피드 조회 실패 (HTTP ${res.status})`);
  return parseFeed(await res.json(), new Date().toISOString());
}

async function fromOanor(key: string, fetchImpl: typeof fetch): Promise<FearGreedCnn> {
  const res = await fetchImpl(OANOR_URL, {
    headers: { "x-oanor-key": key, accept: "application/json" },
    signal: AbortSignal.timeout(15000),
  });
  if (res.status === 401 || res.status === 403) throw new Error("oanor 키가 거부되었습니다");
  if (res.status === 402 || res.status === 429) throw new Error("oanor 요금제 한도를 넘었습니다");
  if (!res.ok) throw new Error(`oanor 조회 실패 (HTTP ${res.status})`);
  return parseOanor(await res.json(), new Date().toISOString());
}

export async function getFearGreedCnn(
  kv: KVNamespace,
  key: string | undefined,
  ttlSec?: string,
  fetchImpl: typeof fetch = fetch,
): Promise<FearGreedCnn> {
  const hit = (await kv.get(KV_KEY, "json")) as FearGreedCnn | null;
  if (hit) return { ...hit, cached: true };

  let out: FearGreedCnn;
  try {
    out = await fromFeed(fetchImpl);
  } catch (e) {
    if (!key) throw e;
    try {
      out = await fromOanor(key, fetchImpl);
    } catch (e2) {
      throw new Error(`CNN 발표치 조회 실패: ${(e as Error).message}; ${(e2 as Error).message}`);
    }
  }
  const ttl = Math.max(300, Number(ttlSec) || DEFAULT_TTL_SEC);
  await kv.put(KV_KEY, JSON.stringify(out), { expirationTtl: ttl });
  return out;
}
