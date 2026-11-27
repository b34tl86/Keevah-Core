import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { withCaps } from "@/test/caps";
import { makeMe, renderPage } from "@/test/render";
import type { Me } from "@/types/api";
import { filtersWith, makeTemplate } from "../test-utils";
import type { ReportTemplate } from "../templates";
import { ScheduleDialog } from "./ScheduleDialog";
import { makePerson, makeSchedule, mockCreate, mockRecipients } from "./test-utils";

function show(me: Me, template: ReportTemplate = makeTemplate(), schedule?: ReturnType<typeof makeSchedule>) {
  return renderPage(<ScheduleDialog template={template} schedule={schedule} open onOpenChange={() => undefined} />, { me });
}
const dialog = async () => screen.findByRole("dialog", { name: /schedul/i });

it("lists only the person themself without Share report templates", async () => {
  mockRecipients({ people: [makePerson()] });
  show(makeMe("manager"));
  const d = await dialog();
  expect(await within(d).findByRole("checkbox", { name: /Mo Manager/ })).toBeChecked();
  expect(within(d).getAllByRole("checkbox")).toHaveLength(1);
  expect(within(d).getByText("Sending it to others needs Share report templates.")).toBeInTheDocument();
});

it("disables the attachment choice, and says why, when no email domains are allowed", async () => {
  mockRecipients({ attachments_allowed: false });
  show(makeMe("manager"));
  const d = await dialog();
  expect(await within(d).findByText("No email domains are allowed for attachments yet, so it sends a link.")).toBeInTheDocument();
  expect(within(d).getByRole("radio", { name: "An attachment" })).toBeDisabled();
  expect(within(d).getByRole("radio", { name: "A link" })).toBeChecked();
});

it("disables the attachment choice for someone without Download reports", async () => {
  mockRecipients();
  show(withCaps(makeMe("manager"), { remove: ["reports.export"] }));
  const d = await dialog();
  expect(await within(d).findByText("Attachments need Download reports.")).toBeInTheDocument();
  expect(within(d).getByRole("radio", { name: "An attachment" })).toBeDisabled();
});

it("offers a file format only for an attachment, and explains who gets the file", async () => {
  mockRecipients();
  const { user } = show(makeMe("manager"));
  const d = await dialog();
  expect(within(d).queryByRole("radio", { name: "Excel" })).not.toBeInTheDocument();
  await waitFor(() => expect(within(d).getByRole("radio", { name: "An attachment" })).toBeEnabled());
  await user.click(within(d).getByRole("radio", { name: "An attachment" }));
  expect(within(d).getByRole("radio", { name: "Excel" })).toBeInTheDocument();
  expect(within(d).getByText(/Only people with Download reports whose address is at an allowed domain get the file/)).toBeInTheDocument();
});

it("only sends a this-month or last-month template monthly", async () => {
  mockRecipients();
  show(makeMe("manager"), makeTemplate({ filters: filtersWith({ range: "last_month" }) }));
  const d = await dialog();
  expect(within(d).getByRole("radio", { name: "Daily" })).toBeDisabled();
  expect(within(d).getByRole("radio", { name: "Weekly" })).toBeDisabled();
  expect(within(d).getByRole("radio", { name: "Monthly" })).toBeChecked();
  expect(within(d).getByText("A report on this month or last month can only be sent monthly.")).toBeInTheDocument();
  expect(within(d).getByLabelText("On day")).toBeInTheDocument();
});

it("names the schedule's organisation and its time zone under the time, not the person's own", async () => {
  mockRecipients({ organisation: "Harbourline", time_zone: "Asia/Dubai" });
  show(makeMe("manager", { time_zone: "Europe/London" }));
  const d = await dialog();
  expect(await within(d).findByText("In Asia/Dubai, Harbourline's time zone.")).toBeInTheDocument();
});

it("names an existing schedule's own time zone", async () => {
  mockRecipients({ organisation: "Harbourline", time_zone: "Asia/Dubai" });
  show(makeMe("manager"), makeTemplate(), makeSchedule({ time_zone: "Asia/Tokyo" }));
  const d = await dialog();
  expect(within(d).getByText(/^In Asia\/Tokyo/)).toBeInTheDocument();
});

it("takes off, and says so, recipients who can no longer receive it", async () => {
  const gone = makePerson({ membership_id: 13, name: "Gone", email: null, is_you: false });
  mockRecipients({ people: [makePerson()] });
  const changes: unknown[] = [];
  server.use(http.put("/api/report-schedules/:id", async ({ request }) => {
    changes.push(await request.json());
    return HttpResponse.json(makeSchedule());
  }));
  const { user } = show(makeMe("owner"), makeTemplate(), makeSchedule({ recipients: [makePerson(), gone] }));
  const d = await dialog();
  expect(await within(d).findByText("1 person who can no longer receive this will be taken off.")).toBeInTheDocument();
  await user.click(within(d).getByRole("button", { name: "Save schedule" }));
  await waitFor(() => expect(changes).toHaveLength(1));
  expect(changes[0]).toMatchObject({ recipients: [11] });
});

it("saves a weekly schedule to yourself", async () => {
  mockRecipients();
  const bodies = mockCreate();
  const { user } = show(makeMe("manager"));
  const d = await dialog();
  await user.click(within(d).getByRole("radio", { name: "Weekly" }));
  expect(within(d).getByLabelText("On")).toBeInTheDocument();
  await within(d).findByRole("checkbox", { name: /Mo Manager/ });
  await user.click(within(d).getByRole("button", { name: "Save schedule" }));
  await waitFor(() => expect(bodies).toHaveLength(1));
  expect(bodies[0]).toEqual({ template_id: 12, every: "week", at: "08:00", weekday: 0, monthday: 1, delivery: "link", format: "pdf", recipients: [11] });
});

it("shows a refusal about someone who can't open the template under To", async () => {
  mockRecipients({ people: [makePerson(), makePerson({ membership_id: 12, name: "Manager", email: null, is_you: false })] });
  mockCreate({ status: 422, detail: "Manager can't open this template. Share it with them first." });
  const { user } = show(makeMe("owner"));
  const d = await dialog();
  await user.click(await within(d).findByRole("checkbox", { name: /^Manager$/ }));
  await user.click(within(d).getByRole("button", { name: "Save schedule" }));
  const to = within(d).getByRole("group", { name: "To" });
  expect(await within(to).findByText("Manager can't open this template. Share it with them first.")).toBeInTheDocument();
});

it("disables a person who can't open the template", async () => {
  mockRecipients({ people: [makePerson(), makePerson({ membership_id: 12, name: "Rae", email: "rae@example.com", is_you: false, can_open: false })] });
  show(makeMe("owner"));
  const d = await dialog();
  expect(await within(d).findByRole("checkbox", { name: /Rae/ })).toBeDisabled();
  expect(within(d).getByText("Can't open this template")).toBeInTheDocument();
});

it("starts an edit from the schedule's own choices", async () => {
  mockRecipients();
  show(makeMe("manager"), makeTemplate(), makeSchedule({ every: "month", monthday: 15, at: "09:30" }));
  const d = await dialog();
  expect(within(d).getByRole("radio", { name: "Monthly" })).toBeChecked();
  expect(within(d).getByLabelText("On day")).toHaveValue("15");
  expect(within(d).getByLabelText("At")).toHaveValue("09:30");
});

it("lets a recipient who can no longer open the template be unticked, and saves", async () => {
  const rae = makePerson({ membership_id: 12, name: "Rae", email: null, is_you: false, can_open: false });
  mockRecipients({ people: [makePerson(), rae] });
  const changes: unknown[] = [];
  server.use(http.put("/api/report-schedules/:id", async ({ request }) => {
    changes.push(await request.json());
    return HttpResponse.json(makeSchedule());
  }));
  const { user } = show(makeMe("owner"), makeTemplate(), makeSchedule({ recipients: [makePerson(), rae] }));
  const d = await dialog();
  const box = await within(d).findByRole("checkbox", { name: /Rae/ });
  expect(box).toBeChecked();
  expect(box).toBeEnabled();
  await user.click(box);
  await user.click(within(d).getByRole("button", { name: "Save schedule" }));
  await waitFor(() => expect(changes).toHaveLength(1));
  expect(changes[0]).toMatchObject({ recipients: [11] });
});

it("says when the people couldn't be loaded, and tries again", async () => {
  let calls = 0;
  server.use(http.get("/api/report-schedules/recipients", () => {
    calls += 1;
    return calls === 1 ? HttpResponse.json({ detail: "Nope" }, { status: 500 })
      : HttpResponse.json({ people: [makePerson()], attachments_allowed: true });
  }));
  const { user } = show(makeMe("manager"));
  const d = await dialog();
  expect(await within(d).findByRole("alert")).toHaveTextContent("Couldn't load the people");
  await user.click(within(d).getByRole("button", { name: "Try again" }));
  expect(await within(d).findByRole("checkbox", { name: /Mo Manager/ })).toBeInTheDocument();
});
