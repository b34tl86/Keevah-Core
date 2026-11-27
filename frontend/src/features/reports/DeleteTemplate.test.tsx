import { screen, waitFor, within } from "@testing-library/react";
import { makeMe } from "@/test/render";
import { scheduleKeys } from "./schedules/api";
import { makeReportResult, makeTemplate, mockCatalog, mockTemplate, mockTemplateDelete, mockTemplateRun, open } from "./test-utils";

beforeEach(() => { mockCatalog(); });

it("deletes the template once its name is typed, starting on Cancel", async () => {
  mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", can_manage: true, shared_with: ["Manager"] }));
  mockTemplateRun(makeReportResult());
  const deleted = mockTemplateDelete();
  const { user, router, queryClient } = open(makeMe("manager"));
  queryClient.setQueryData(scheduleKeys.list(12, null), []);
  const zone = await screen.findByRole("region", { name: "Danger zone" });
  await user.click(within(zone).getByRole("button", { name: "Delete template…" }));
  const dialog = screen.getByRole("alertdialog", { name: "Delete Weekly sales" });
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  const confirm = within(dialog).getByRole("button", { name: "Delete template" });
  expect(confirm).toBeDisabled();
  expect(within(dialog).getByText("Clone it first if you want to keep a copy.")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText("Type the template's name to confirm"), "Weekly sales");
  await user.click(confirm);
  await waitFor(() => expect(deleted).toHaveLength(1));
  await waitFor(() => expect(router.state.location.pathname).toBe("/reports"));
  expect(await screen.findByText("Deleted Weekly sales")).toBeInTheDocument();
  expect(queryClient.getQueryState(scheduleKeys.list(12, null))?.isInvalidated).toBe(true); // its scheduled emails went with it
});
it("doesn't suggest cloning a template nobody else has", async () => {
  mockTemplate(makeTemplate({ name: "Mine", can_manage: true, shared_with: [] }));
  mockTemplateRun(makeReportResult());
  const { user } = open(makeMe("manager"));
  await user.click(await screen.findByRole("button", { name: "Delete template…" }));
  const dialog = screen.getByRole("alertdialog", { name: "Delete Mine" });
  expect(within(dialog).queryByText("Clone it first if you want to keep a copy.")).not.toBeInTheDocument();
});
it("isn't offered to someone who can't change the template", async () => {
  mockTemplate(makeTemplate({ can_manage: false, is_owner: false }));
  mockTemplateRun(makeReportResult());
  open(makeMe("manager"));
  await screen.findByRole("heading", { level: 1 });
  expect(screen.queryByRole("region", { name: "Danger zone" })).not.toBeInTheDocument();
});
