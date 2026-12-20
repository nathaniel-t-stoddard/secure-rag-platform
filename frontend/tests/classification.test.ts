import { describe, expect, it } from "vitest";
import { bannerText, departmentName, portion } from "@/lib/classification";

describe("markings", () => {
  it("builds the reader's banner from clearance, departments and groups", () => {
    expect(bannerText({ clearance: "PUBLIC", departments: [], needToKnow: [] })).toBe("CORVANE PUBLIC");
    expect(bannerText({ clearance: "INTERNAL", departments: ["ENGINEERING"], needToKnow: [] })).toBe(
      "CORVANE INTERNAL // ENGINEERING",
    );
    expect(bannerText({ clearance: "RESTRICTED", departments: ["SECURITY"], needToKnow: ["ir-2026-014"] })).toBe(
      "CORVANE RESTRICTED // SECURITY // IR-2026-014",
    );
  });

  it("builds portion marks and department names", () => {
    expect(portion("CONFIDENTIAL", ["CONTRACTS"], "bid-nightjar")).toEqual({
      letter: "C",
      compartments: ["CONTRACTS", "bid-nightjar"],
    });
    expect(departmentName("HR")).toBe("HR");
    expect(departmentName("FINANCE")).toBe("Finance");
  });
});
