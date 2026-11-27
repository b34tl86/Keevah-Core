import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { makeMe, renderPage } from "@/test/render";
import { server } from "@/test/msw";
import { makeTemplate } from "../test-utils";
import { SchedulesSection } from "./SchedulesSection";
import { makePerson, makeSchedule, mockRecipients, mockSchedules } from "./test-utils";

const show = () => renderPage(<SchedulesSection template={makeTemplate()} />, { me: makeMe("manager") });

it("describes each schedule and when it next goes", async () => {
  mockSchedules([makeSchedule({
    delivery: "attachment", format: "xlsx",
    recipients: [makePerson(), makePerson({ membership_id: 12, name: "Rae", is_you: false })],
    last_run: { at: "2026-11-23T08:00:00", status: "sent", reason: null, sent: 2, skipped: 1, failed: 0 },
  })]);
  show();
  const section = await screen.findByRole("region", { name: "Scheduled emails" });
  expect(await within(section).findByText("Weekly on Monday at 08:00")).toBeInTheDocument();
  expect(within(section).getByText(/To 2 people/)).toBeInTheDocument();
  expect(within(section).getByText(/As Excel attachments/)).toBeInTheDocument();
  expect(within(section).getByText("Active")).toBeInTheDocument();
  expect(within(section).getByText("Next: Mon 30 Nov, 08:00")).toBeInTheDocument();
  expect(within(section).getByText(/Last sent .*: 2 sent, 1 skipped/)).toBeInTheDocument();
});

it("shows a paused schedule's reason and offers Check and resume", async () => {
  mockSchedules([makeSchedule({ status: "paused", paused_reason: "template_changed", next_run_at: null })]);
  const resumed: string[] = [];
  server.use(http.post("/api/report-schedules/:id/resume", ({ params }) => {
    resumed.push(String(params.id));
    return HttpResponse.json(makeSchedule());
  }));
  const { user } = show();
  expect(await screen.findByText("Paused: someone else changed the template. Check it, then resume.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Send now" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Check and resume" }));
  await waitFor(() => expect(resumed).toEqual(["3"]));
});

it("asks before deleting, starting on Cancel", async () => {
  mockSchedules([makeSchedule()]);
  const deleted: string[] = [];
  server.use(http.delete("/api/report-schedules/:id", ({ params }) => {
    deleted.push(String(params.id));
    return new HttpResponse(null, { status: 204 });
  }));
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Delete…" }));
  const confirm = await screen.findByRole("alertdialog", { name: "Delete the weekly on monday at 08:00 email of Weekly sales" });
  expect(within(confirm).getByText("It stops for everyone it goes to. This can't be undone.")).toBeInTheDocument();
  expect(within(confirm).getByRole("button", { name: "Cancel" })).toHaveFocus();
  expect(deleted).toEqual([]);
  await user.click(within(confirm).getByRole("button", { name: "Delete schedule" }));
  await waitFor(() => expect(deleted).toEqual(["3"]));
});

it("says a send now is on its way", async () => {
  mockSchedules([makeSchedule()]);
  server.use(http.post("/api/report-schedules/:id/send-now", () => HttpResponse.json({ queued: true }, { status: 202 })));
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Send now" }));
  expect(await screen.findByText("Sending within a minute.")).toBeInTheDocument();
});

it("shows a send-now refusal inline", async () => {
  mockSchedules([makeSchedule()]);
  server.use(http.post("/api/report-schedules/:id/send-now", () =>
    HttpResponse.json({ detail: "Send now works 3 times an hour for each schedule. Try again later." }, { status: 429 })));
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Send now" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Send now works 3 times an hour");
});

it("opens the dialog to edit a schedule", async () => {
  mockSchedules([makeSchedule()]);
  mockRecipients();
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Edit" }));
  expect(await screen.findByRole("dialog", { name: "Change the scheduled email" })).toBeInTheDocument();
});

it("says why a run that sent nothing didn't, as Last run", async () => {
  mockSchedules([makeSchedule({ last_run: { at: "2026-11-23T08:00:00", status: "skipped", reason: "no_tls", sent: 0, skipped: 1, failed: 0 } })]);
  show();
  expect(await screen.findByText("Last run 23 Nov: The mail server isn't encrypted")).toBeInTheDocument();
  expect(screen.queryByText(/Last sent/)).not.toBeInTheDocument();
});

it("still reads Last sent for a run that partly went", async () => {
  mockSchedules([makeSchedule({ last_run: { at: "2026-11-23T08:00:00", status: "sent", reason: null, sent: 1, skipped: 0, failed: 1 } })]);
  show();
  expect(await screen.findByText("Last sent 23 Nov: 1 sent, 0 skipped, 1 failed")).toBeInTheDocument();
});
