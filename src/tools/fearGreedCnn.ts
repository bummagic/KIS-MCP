/**
 * CNN 공포·탐욕 지수 발표치 조회: get_fear_greed_cnn (조회 전용).
 *
 * oanor 마켓플레이스의 "Stock Market Fear & Greed Index API"(CNN 발표치 중계)를 쓴다.
 * 키는 Cloudflare 비밀값 OANOR_KEY로만 받으며 응답·로그에 넣지 않는다.
 * 무료 요금제 한도를 지키기 위해 KV에 캐시한다(기본 1시간, OANOR_TTL_SEC로 조정).
 * 외부 주소는 고정값만 쓴다.
 */

const API_URL = "https://api.oanor.com/stockfeargreed-api/v1/index";
const KV_KEY = "fg:cnn:v1";
const DEFAULT_TTL_SEC = 3600;

export interface FearGreedCnn {
  score: number;
  rating: string;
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

export function parseOanor(body: unknown, fetchedAt: string): FearGreedCnn {
  const d = (body as { data?: Record<string, unknown> } | null)?.data;
  const score = num(d?.score);
  if (!d || score == null) throw new Error("CNN 공포·탐욕 응답에서 점수를 찾지 못했습니다");
  return {
    score,
    rating: String(d.rating ?? ""),
    updated: typeof d.updated === "string" ? d.updated : null,
    previousClose: num(d.previous_close),
    week1: num(d.week_ago),
    month1: num(d.month_ago),
    year1: num(d.year_ago),
    source: "CNN Business (oanor 중계)",
    fetchedAt,
    cached: false,
  };
}

export async function getFearGreedCnn(
  kv: KVNamespace,
  key: string | undefined,
  ttlSec?: string,
  fetchImpl: typeof fetch = fetch,
): Promise<FearGreedCnn> {
  if (!key) {
    throw new Error("CNN 발표치 조회 키(OANOR_KEY)가 설정되지 않았습니다. wrangler secret put OANOR_KEY 로 등록하세요.");
  }
  const hit = (await kv.get(KV_KEY, "json")) as FearGreedCnn | null;
  if (hit) return { ...hit, cached: true };

  const res = await fetchImpl(API_URL, {
    headers: { "x-oanor-key": key, accept: "application/json" },
    signal: AbortSignal.timeout(15000),
  });
  if (res.status === 401 || res.status === 403) throw new Error("CNN 발표치 조회 키가 거부되었습니다 (키 확인 필요)");
  if (res.status === 429) throw new Error("CNN 발표치 조회 한도를 넘었습니다 (요금제 한도 확인)");
  if (!res.ok) throw new Error(`CNN 발표치 조회 실패 (HTTP ${res.status})`);

  const out = parseOanor(await res.json(), new Date().toISOString());
  const ttl = Math.max(600, Number(ttlSec) || DEFAULT_TTL_SEC);
  await kv.put(KV_KEY, JSON.stringify(out), { expirationTtl: ttl });
  return out;
}
