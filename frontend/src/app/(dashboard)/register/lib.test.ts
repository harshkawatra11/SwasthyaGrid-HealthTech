import { afterEach, describe, expect, it, vi } from "vitest";
import { scanPage, type RegisterDraft } from "./lib";

const draft: RegisterDraft = {
  draft_id: "d9",
  facility_id: "kota_phc_4",
  facility_name: "PHC Kota-4",
  lines: [],
  transcript: "Register page, 0 rows",
  language: "en-IN",
  parser: "scan:Sarvam Document AI",
  read_back: [],
};

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

afterEach(() => vi.unstubAllGlobals());

describe("scanPage", () => {
  it("posts the photo as form data and polls until the draft is ready", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json({ job_id: "job 1" }, 202))
      .mockResolvedValueOnce(json({ status: "processing", draft: null }))
      .mockResolvedValueOnce(json({ status: "ready", draft }));
    vi.stubGlobal("fetch", fetchMock);
    const file = new File(["x"], "page.jpg", { type: "image/jpeg" });

    await expect(scanPage("kota_phc_4", file, 1)).resolves.toEqual(draft);

    expect(fetchMock).toHaveBeenCalledTimes(3);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/api/v1/register/scan");
    expect(init.method).toBe("POST");
    const form = init.body as FormData;
    expect(form).toBeInstanceOf(FormData);
    expect(form.get("facility_id")).toBe("kota_phc_4");
    expect((form.get("file") as File).name).toBe("page.jpg");
    expect(String(fetchMock.mock.calls[2][0])).toContain("/api/v1/register/scan/job%201");
  });
});
