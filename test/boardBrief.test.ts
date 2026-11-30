import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { parseBoard } from "../src/tools/boardBrief.js";

describe("parseBoard", () => {
  it("시황판 HTML에서 요약 블록을 읽는다", () => {
    const html = readFileSync(new URL("../pages/index.html", import.meta.url), "utf8");
    const r = parseBoard(html);
    expect(r.M && typeof r.M.alert).toBe("string");
    expect(r.brief?.t).toMatch(/1분 시황 보고/);
    expect(Array.isArray(r.brief?.s)).toBe(true);
    expect(typeof r.cnn?.v).toBe("number");
    expect(Array.isArray(r.com?.rows)).toBe(true);
    expect(r.notes).toEqual([]);
  });
});
