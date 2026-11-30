import { describe, it, expect } from "vitest";
import { getFearGreedCnn, parseOanor } from "../src/tools/fearGreedCnn";

const SAMPLE = {
  data: {
    index: "CNN Fear & Greed (US stocks)",
    score: 29.69,
    rating: "fear",
    source: "CNN Business",
    updated: "2026-06-11T23:59:42+00:00",
    week_ago: 53.89,
    year_ago: 64.2,
    month_ago: 66.63,
    previous_close: 27.46,
  },
  success: true,
};

function memKv() {
  const m = new Map<string, string>();
  return {
    get: async (k: string, t?: string) => (m.has(k) ? (t === "json" ? JSON.parse(m.get(k)!) : m.get(k)) : null),
    put: async (k: string, v: string) => void m.set(k, v),
  } as unknown as KVNamespace;
}

describe("get_fear_greed_cnn", () => {
  it("parses the oanor response", () => {
    const r = parseOanor(SAMPLE, "t");
    expect(r.score).toBe(29.7);
    expect(r.previousClose).toBe(27.5);
    expect(r.week1).toBe(53.9);
    expect(r.rating).toBe("fear");
  });

  it("requires the key", async () => {
    await expect(getFearGreedCnn(memKv(), undefined)).rejects.toThrow("OANOR_KEY");
  });

  it("caches and does not leak the key", async () => {
    let calls = 0;
    const f = (async (_u: string, init: RequestInit) => {
      calls++;
      expect((init.headers as Record<string, string>)["x-oanor-key"]).toBe("k");
      return new Response(JSON.stringify(SAMPLE), { status: 200 });
    }) as unknown as typeof fetch;
    const kv = memKv();
    const a = await getFearGreedCnn(kv, "k", undefined, f);
    const b = await getFearGreedCnn(kv, "k", undefined, f);
    expect(calls).toBe(1);
    expect(b.cached).toBe(true);
    expect(JSON.stringify(a)).not.toContain('"k"');
  });

  it("maps 429 to a quota message", async () => {
    const f = (async () => new Response("", { status: 429 })) as unknown as typeof fetch;
    await expect(getFearGreedCnn(memKv(), "k", undefined, f)).rejects.toThrow("한도");
  });
});
