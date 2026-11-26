import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import { downloadsQuery, nextPollMs } from "./api";
import { DownloadsList } from "./DownloadsList";
import { makeExportJob, mockDownloads, stubSaving } from "./test-utils";
import type { ExportJob } from "./types";

const renderPage = (me = makeMe("manager")) => renderRoutes([{ path: "/", element: <DownloadsList /> }], { path: "/", me });

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("nextPollMs backs off from 2 to 30 seconds", () => {
  expect([0, 1, 2, 3, 4, 9].map(nextPollMs)).toEqual([2000, 4000, 8000, 16000, 30000, 30000]);
});
it("polls only while something is preparing, never in a hidden tab", () => {
  const options = downloadsQuery(7);
  expect(options.refetchIntervalInBackground).toBe(false);
  expect(options.refetchOnWindowFocus).toBe(true);
  const asQuery = (data: ExportJob[], count = 1, errors = 0) => ({ state: { data, dataUpdateCount: count, errorUpdateCount: errors } }) as never;
  const interval = options.refetchInterval as (q: never) => number | false;
  expect(interval(asQuery([makeExportJob({ status: "ready" })]))).toBe(false);
  expect(interval(asQuery([makeExportJob({ status: "preparing" })]))).toBe(2000);
  expect(interval(asQuery([makeExportJob({ status: "preparing" })], 2))).toBe(4000);
  expect(interval(asQuery([makeExportJob({ status: "preparing" })], 3))).toBe(8000);
  // A failed ask counts as one, so an outage keeps backing off.
  expect(interval(asQuery([makeExportJob({ status: "preparing" })], 3, 1))).toBe(16000);
  expect(interval(asQuery([makeExportJob({ status: "preparing" })], 3, 3))).toBe(30000);
  // Nothing is preparing any more: the count starts over for the next download.
  expect(interval(asQuery([makeExportJob({ status: "ready" })], 4))).toBe(false);
  expect(interval(asQuery([makeExportJob({ status: "preparing" })], 5))).toBe(2000);
});
it("lists each download with its state as a dot and a word", async () => {
  mockDownloads([
    makeExportJob({ id: "r".repeat(22), status: "ready", rows: 12345 }),
    makeExportJob({ id: "p".repeat(22), status: "preparing" }),
    makeExportJob({ id: "f".repeat(22), status: "failed", error: "This download couldn't be prepared. Try again." }),
    makeExportJob({ id: "e".repeat(22), status: "expired" }),
  ]);
  renderPage();
  const list = await screen.findByRole("list", { name: "Downloads" });
  expect(within(list).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    expect.stringMatching(/Call detail · Excel.*12,345 rows.*Ready/), expect.stringMatching(/Preparing…/),
    expect.stringMatching(/Failed.*This download couldn't be prepared\. Try again\./), expect.stringMatching(/Expired/)]);
  expect(within(list).getAllByRole("button", { name: "Download" })).toHaveLength(1);
  // A job that fails while the page is open is announced (a live region)
  expect(within(list).getByRole("status")).toHaveTextContent("This download couldn't be prepared. Try again.");
  expect(screen.getByText("Downloads of 5,000 rows or more are prepared here. Each is kept for 24 hours.")).toBeInTheDocument();
});
it("says when a download stopped at the limit", async () => {
  mockDownloads([makeExportJob({ status: "ready", truncated: true })]);
  renderPage();
  expect(await screen.findByText(/6,000 rows · asked for .*, stopped at the limit/)).toBeInTheDocument();
});
it("says when there is nothing", async () => {
  mockDownloads([]);
  renderPage();
  expect(await screen.findByText("Nothing here yet.")).toBeInTheDocument();
});
it("says when the list couldn't load, and tries again", async () => {
  mockDownloads({ status: 500 });
  const { user } = renderPage();
  expect(await screen.findByText("Couldn't load your downloads")).toBeInTheDocument();
  mockDownloads([makeExportJob({ status: "ready" })]);
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("button", { name: "Download" })).toBeInTheDocument();
});
it("saves a ready file, and says inline why it can't", async () => {
  const saved = stubSaving();
  mockDownloads([makeExportJob({ id: "r".repeat(22), status: "ready" })]);
  server.use(http.get("/api/reports/exports/:id/download", () =>
    new HttpResponse("PK", { headers: { "Content-Disposition": 'attachment; filename="call-detail-20261124-100500.xlsx"' } })));
  const { user } = renderPage();
  await user.click(await screen.findByRole("button", { name: "Download" }));
  await waitFor(() => expect(saved).toEqual(["call-detail-20261124-100500.xlsx"]));
  server.use(http.get("/api/reports/exports/:id/download", () =>
    HttpResponse.json({ detail: "Your access has changed since this download was prepared" }, { status: 410 })));
  await user.click(screen.getByRole("button", { name: "Download" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Your access has changed since this download was prepared");
});
it("isn't shown to someone who can't download, nor to an operator on all organisations", async () => {
  const asked = mockDownloads([]);
  renderPage(makeMe("manager", { active: { ...makeMe("manager").active!, capabilities: ["reports.view"] } }));
  renderPage(makeMe("super_admin"));
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(screen.queryByRole("heading", { name: "Downloads" })).not.toBeInTheDocument();
  expect(asked).toEqual([]);
});

// Polling on fake timers. Only the intervals are faked, so the network answers as it does in life.
const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
// vi.waitFor moves fake time on at every check, which would spoil the counts; wait in real time (only intervals are faked).
const until = async (check: () => void) => {
  for (let i = 0; ; i++) {
    try { return check(); } catch (error) { if (i > 400) throw error; await new Promise((resolve) => setTimeout(resolve, 5)); }
  }
};

// Each answer shows a different row count, so the test knows the page has the answer (and the interval is re-armed) before it moves the clock.
function mockCountingDownloads(statusAt: (n: number) => "preparing" | "ready") {
  const asked: number[] = [];
  server.use(http.get("/api/reports/exports", () => {
    asked.push(asked.length + 1);
    return HttpResponse.json([makeExportJob({ status: statusAt(asked.length), rows: 5_000 + asked.length })]);
  }));
  return asked;
}
const shown = (n: number) => until(() => expect(screen.getByText(new RegExp(`^${(5_000 + n).toLocaleString("en-US")} rows`))).toBeInTheDocument());

it("asks again after 2, 4 and 8 seconds while a download is preparing, then stops once it is ready", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  const asked = mockCountingDownloads((n) => (n < 4 ? "preparing" : "ready"));
  renderPage();
  await shown(1);
  await tick(1_999);
  expect(asked).toHaveLength(1);
  await tick(1);
  await shown(2);
  await tick(3_999);
  expect(asked).toHaveLength(2);
  await tick(1);
  await shown(3);
  await tick(7_999);
  expect(asked).toHaveLength(3);
  await tick(1);
  await shown(4);
  expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
  await tick(120_000);
  expect(asked).toHaveLength(4);
});
it("doesn't ask again while the tab is hidden", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  const asked = mockDownloads([makeExportJob({ status: "preparing" })]);
  renderPage();
  await until(() => expect(screen.getByText("Preparing…")).toBeInTheDocument());
  await tick(60_000);
  expect(asked).toHaveLength(1);
});
