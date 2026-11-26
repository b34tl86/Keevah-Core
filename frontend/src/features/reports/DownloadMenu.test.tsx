import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { DownloadMenu } from "./DownloadMenu";
import { makeExportJob, mockExport, stubSaving } from "./test-utils";
import { DEFAULT_FILTERS } from "./useReportFilters";

it("keeps focus on Download while a file is prepared, and won't start another", async () => {
  stubSaving();
  let finish!: () => void;
  const done = new Promise<void>((resolve) => { finish = resolve; });
  let asked = 0;
  server.use(http.post("/api/reports/:key/export", async () => {
    asked += 1;
    await done;
    return new HttpResponse("a,b\n", { headers: { "Content-Disposition": 'attachment; filename="r.csv"' } });
  }));
  const { user } = renderPage(<DownloadMenu reportKey="department_summary" filters={DEFAULT_FILTERS} />, { me: makeMe("manager") });
  await user.click(screen.getByRole("button", { name: "Download" }));
  await user.click(screen.getByRole("menuitem", { name: "CSV" }));
  const trigger = await screen.findByRole("button", { name: "Preparing…" });
  expect(trigger).toHaveAttribute("aria-disabled", "true");
  expect(trigger).toBeEnabled();
  expect(trigger).toHaveFocus();
  await user.click(trigger);
  expect(screen.queryByRole("menuitem")).not.toBeInTheDocument();
  finish();
  expect(await screen.findByText("Downloaded r.csv")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Download" })).not.toHaveAttribute("aria-disabled", "true");
  expect(asked).toBe(1);
});

it("says a large download is being prepared and links to Downloads", async () => {
  const saved = stubSaving();
  mockExport({ preparing: makeExportJob() });
  const { user } = renderPage(<DownloadMenu reportKey="call_detail" filters={DEFAULT_FILTERS} />, { me: makeMe("manager") });
  await user.click(screen.getByRole("button", { name: "Download" }));
  await user.click(screen.getByRole("menuitem", { name: "Excel" }));
  expect(await screen.findByText("Preparing your download. Find it under Downloads on the Reports page.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Open Downloads" })).toBeInTheDocument();
  expect(saved).toEqual([]);
  expect(screen.getByRole("button", { name: "Download" })).not.toHaveAttribute("aria-disabled", "true");
});
