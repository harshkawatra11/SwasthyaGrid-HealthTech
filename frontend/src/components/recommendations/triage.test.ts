import { describe, expect, it } from "vitest";
import { triageText, type TriageItem } from "./triage";

const item = (over: Partial<TriageItem> = {}): TriageItem => ({
  recommendation_id: "r1",
  rank: 1,
  share: 0.35,
  above_priority: false,
  ...over,
});

describe("triageText", () => {
  it("names the delivery to send first and explains the number", () => {
    const t = triageText(item(), 16);
    expect(t.label).toBe("Prism: send first");
    expect(t.title).toContain("compared 16 pending deliveries");
    expect(t.title).toContain("35%");
  });

  it("asks for another look when the engine ranked it lower", () => {
    const t = triageText(item({ rank: 3, above_priority: true }), 16);
    expect(t.label).toBe("Prism: no. 3 in line, look again");
    expect(t.title).toContain("did not mark it critical");
  });
});
