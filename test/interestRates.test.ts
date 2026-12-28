import { describe, expect, it } from "vitest";
import { mapRows } from "../src/tools/interestRates.js";

describe("interestRates", () => {
  it("maps rows and signs", () => {
    const r = mapRows([
      { bcdt_code: "Y0202", hts_kor_isnm: "미국 10년T-NOTE 수익률", bond_mnrt_prpr: "4.5600", prdy_vrss_sign: "5", bond_mnrt_prdy_vrss: "0.0100", stck_bsop_date: "20240411" },
      { bcdt_code: "", bond_mnrt_prpr: "1" },
    ]);
    expect(r).toEqual([{ code: "Y0202", name: "미국 10년T-NOTE 수익률", rate: 4.56, change: -0.01, date: "2024-04-11" }]);
  });
});
