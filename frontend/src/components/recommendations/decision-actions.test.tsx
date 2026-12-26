import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RecommendationV2 } from "@/lib/api/types";
import { ApproveAction } from "./decision-actions";

vi.mock("@/lib/roleContext", () => ({
  useRole: () => ({ role: "district_admin" }),
  roleLabels: { district_admin: "District Administrator" },
  roleCapabilities: { district_admin: { canApprove: true } },
}));

afterEach(cleanup);

const rec = (quantity: number) =>
  ({ id: "r1", quantity, quantity_or_detail: `${quantity} vials`, unit: "vial", type: "replenishment", subject: "Anti-Snake Venom", reasons: [], distance_km: 20.1, eta_minutes: 51 }) as unknown as RecommendationV2;

describe("ApproveAction", () => {
  it("approves the quantity on the card after live stock changes it", () => {
    const { rerender } = render(<ApproveAction rec={rec(39)} sourceName="Warehouse" targetName="PHC" />);
    rerender(<ApproveAction rec={rec(41)} sourceName="Warehouse" targetName="PHC" />);
    fireEvent.click(screen.getByTestId("approve-r1"));
    expect(screen.getByLabelText(/Quantity/)).toHaveValue("41");
  });
});
