import { describe, it, expect } from "vitest";
import { getFearGreedCnn, parseFeed, parseOanor, ratingOf } from "../src/tools/fearGreedCnn";

const FEED = {
  id: "cnn-fng",
  updated: "2026-12-27T01:10:44.626Z",
  points: [
    ["2025-12-23", 40],
    ["2026-11-21", 20],
    ["2026-11-24", 22],
    ["2026-12-16", 35],
    ["2026-12-17", 37.4],
    ["2026-12-23", 51.7429],
    ["2026-12-24", 54.2857],
  ],
};

const OANOR = {
  data: { score: 29.69, rating: "fear", updated: "2026-06-11T23:59:42+00:00", week_ago: 53.89, year_ago: 64.2, month_ago: 66.63, previous_close: 27.46 },
};

function memKv() {
  const m = new Map<string, string>();
  return {
    get: async (k: string, t?: string) => (m.has(k) ? (t === "json" ? JSON.parse(m.get(k)!) : m.get(k)) : null),
    put: async (k: string, v: string) => void m.set(k, v),
  } as unknown as KVNamespace;
}

describe("get_fear_greed_cnn", () => {
  it("parses the public feed", () => {
    const r = parseFeed(FEED, "t");
    expect(r).toMatchObject({ score: 54.3, rating: "neutral", date: "2026-12-24", previousClose: 51.7, week1: 37.4, month1: 22, year1: 40 });
  });

  it("rating bands", () => {
    expect([10, 30, 50, 60, 80].map(ratingOf)).toEqual(["extreme fear", "fear", "neutral", "greed", "extreme greed"]);
  });

  it("parses oanor", () => {
    expect(parseOanor(OANOR, "t")).toMatchObject({ score: 29.7, previousClose: 27.5 });
  });

  it("works without a key and caches", async () => {
    let calls = 0;
    const f = (async () => {
      calls++;
      return new Response(JSON.stringify(FEED), { status: 200 });
    }) as unknown as typeof fetch;
    const kv = memKv();
    await getFearGreedCnn(kv, undefined, undefined, f);
    const b = await getFearGreedCnn(kv, undefined, undefined, f);
    expect(calls).toBe(1);
    expect(b.cached).toBe(true);
  });

  it("falls back to oanor when the feed fails", async () => {
    const f = (async (u: string) =>
      String(u).includes("oanor")
        ? new Response(JSON.stringify(OANOR), { status: 200 })
        : new Response("", { status: 500 })) as unknown as typeof fetch;
    const r = await getFearGreedCnn(memKv(), "k", undefined, f);
    expect(r.source).toContain("oanor");
  });

  it("reports both failures", async () => {
    const f = (async (u: string) => new Response("", { status: String(u).includes("oanor") ? 402 : 500 })) as unknown as typeof fetch;
    await expect(getFearGreedCnn(memKv(), "k", undefined, f)).rejects.toThrow("한도");
  });
});
