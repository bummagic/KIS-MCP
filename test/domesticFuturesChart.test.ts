import { describe, expect, it } from "vitest";
import { aggregate, realTime, toBar } from "../src/tools/domesticFuturesChart.js";

const row = (h: string, c: string, v = "1") => ({
  stck_bsop_date: "20261130",
  stck_cntg_hour: h,
  futs_prpr: c,
  futs_oprc: c,
  futs_hgpr: c,
  futs_lwpr: c,
  cntg_vol: v,
});

describe("domesticFuturesChart", () => {
  it("야간 +24시간 표기를 실제 시각으로", () => {
    expect(realTime("20261130", 26 * 60)).toBe("2026-12-01 02:00");
    expect(realTime("20261130", 18 * 60 + 5)).toBe("2026-11-30 18:05");
  });
  it("빈 값·0 가격 제외", () => {
    expect(toBar(row("180000", "0"))).toBeNull();
    expect(toBar({ stck_bsop_date: "x" })).toBeNull();
  });
  it("5분 집계 (자정 넘김)", () => {
    const bars = ["235800", "235900", "240000", "240100", "240500"]
      .map((h, i) => toBar(row(h, String(400 + i)))!)
      .sort((a, b) => a.min - b.min);
    const out = aggregate(bars, 5);
    expect(out.map((b) => b.date)).toEqual(["2026-11-30 23:55", "2026-12-01 00:00", "2026-12-01 00:05"]);
    expect(out[0]).toMatchObject({ open: 400, close: 401, high: 401, low: 400, volume: 2 });
    expect(out[1]).toMatchObject({ open: 402, close: 403 });
  });
});

import { startCursor } from "../src/tools/domesticFuturesChart.js";
describe("startCursor", () => {
  it("야간 자정 이후는 전날 + 24시간", () => {
    expect(startCursor("night", new Date("2026-11-30T17:29:10Z"))).toEqual({ date: "20261130", hour: "262910" });
    expect(startCursor("night", new Date("2026-11-30T10:00:00Z"))).toEqual({ date: "20261130", hour: "190000" });
    expect(startCursor("night", new Date("2026-12-01T03:00:00Z"))).toEqual({ date: "20261130", hour: "300000" });
  });
});
