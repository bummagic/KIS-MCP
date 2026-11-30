import { describe, expect, it } from "vitest";
import { bandKo, computeFearGreed, normCdf } from "../src/tools/fearGreedCalc.js";

const mk = (n: number, f: (i: number) => number) =>
  Array.from({ length: n }, (_, i) => {
    const d = new Date(Date.UTC(2025, 0, 1) + i * 86400000).toISOString().slice(0, 10);
    const c = f(i);
    return { date: d, open: c, high: c, low: c, close: c, volume: 0 };
  });

describe("fearGreedCalc", () => {
  it("normCdf", () => {
    expect(normCdf(0)).toBeCloseTo(0.5, 5);
    expect(normCdf(1.96)).toBeCloseTo(0.975, 3);
    expect(normCdf(-1.96)).toBeCloseTo(0.025, 3);
  });
  it("구간 이름", () => {
    expect(bandKo(10)).toBe("극단적 공포");
    expect(bandKo(50)).toBe("중립");
    expect(bandKo(80)).toBe("극단적 탐욕");
  });
  it("급락 끝 구간은 공포 쪽 점수", () => {
    const n = 500;
    const wave = (i: number) => 100 + 5 * Math.sin(i / 9) + i * 0.05;
    const crash = (i: number) => (i < n - 15 ? wave(i) : wave(n - 15) * (1 - 0.01 * (i - (n - 15))));
    const r = computeFearGreed({
      spy: mk(n, crash),
      ief: mk(n, (i) => 90 + Math.sin(i / 13) + (i > n - 15 ? 0.1 * (i - (n - 15)) : 0)),
      hyg: mk(n, (i) => 75 + Math.sin(i / 11) - (i > n - 15 ? 0.05 * (i - (n - 15)) : 0)),
      lqd: mk(n, (i) => 104 + Math.sin(i / 17)),
      rsp: mk(n, (i) => crash(i) * 0.3 * (i > n - 15 ? 0.995 : 1)),
      vix: mk(n, (i) => (i < n - 15 ? 15 + Math.sin(i / 7) : 15 + 1.5 * (i - (n - 15)))).slice(-100),
    });
    expect(r.score).not.toBeNull();
    expect(r.score as number).toBeLessThan(30);
    expect(r.components.filter((c) => c.score != null).length).toBe(5);
    expect(r.excluded.length).toBe(2);
  });
});
