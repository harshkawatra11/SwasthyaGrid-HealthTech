import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchJson } from "./base";

afterEach(() => vi.unstubAllGlobals());

async function headersFor(body: BodyInit): Promise<Record<string, string>> {
  const fetchMock = vi.fn().mockResolvedValue(new Response("{}"));
  vi.stubGlobal("fetch", fetchMock);
  await fetchJson("/x", { method: "POST", body });
  return fetchMock.mock.calls[0][1].headers;
}

describe("fetchJson content type", () => {
  it("leaves it to the browser for form data, so the boundary is set", async () => {
    expect(await headersFor(new FormData())).not.toHaveProperty("Content-Type");
  });

  it("sends JSON for a string body", async () => {
    expect(await headersFor("{}")).toHaveProperty("Content-Type", "application/json");
  });
});
