import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { setActiveOrgId } from "@/auth/active-org";
import { withCaps } from "@/test/caps";
import { makeMe, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { ReportPage } from "./ReportPage";
import { TemplatePage } from "./TemplatePage";
import type { ShareOptions } from "./templates";
import { makeReportResult, makeTemplate, mockCatalog, mockReport, mockTemplate, mockTemplateClone, mockTemplateList,
  mockTemplateRun, mockTemplateSave, mockTemplateShare } from "./test-utils";

const reportRoutes = [{ path: "/reports/:key", element: <ReportPage /> }, { path: "/reports/t/:id", element: <p>Template opened</p> }];
const renderReport = (path: string, me: Me) => renderRoutes(reportRoutes, { path, me });
const templateRoutes = [{ path: "/reports/t/:id", element: <TemplatePage /> }];
const SALES: ShareOptions = { roles: [{ id: 3, name: "Manager" }], departments: [{ key: "sales", label: "Sales" }] };
const operator = () => ({ ...makeMe("owner"), is_super_admin: true });

async function openSaveDialog(me = makeMe("manager"), shareOptions: ShareOptions | null = null, path = "/reports/call_detail?range=today") {
  mockCatalog(); mockReport(makeReportResult());
  mockTemplateList({ mine: [], shared: [], share_options: shareOptions, can_build: true });
  const rendered = renderReport(path, me);
  await rendered.user.click(await screen.findByRole("button", { name: "Save as template" }));
  return { ...rendered, dialog: screen.getByRole("dialog", { name: "Save as template" }) };
}

afterEach(() => setActiveOrgId(null));

it("saves the report as shown, private by default, and opens it", async () => {
  const { user, router, dialog } = await openSaveDialog();
  const saved = mockTemplateSave(makeTemplate({ id: 21 }));
  await user.type(within(dialog).getByLabelText("Name"), "Today's calls");
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  await waitFor(() => expect(saved).toHaveLength(1));
  expect(saved[0]).toMatchObject({ name: "Today's calls", report_key: "call_detail",
    filters: { range: "today" }, shares: { roles: [], departments: [] } });
  await waitFor(() => expect(router.state.location.pathname).toBe("/reports/t/21"));
});
const NOT_SAVED_NOTE = "Caller number lists and caller name, company and reference searches aren't saved with a template.";
it("says a company search isn't saved with a template", async () => {
  const { dialog } = await openSaveDialog(makeMe("manager"), null, "/reports/call_detail?caller_company=Acme");
  expect(within(dialog).getByText(NOT_SAVED_NOTE)).toBeInTheDocument();
});
it("says nothing of what isn't saved when nothing of it is set", async () => {
  const { dialog } = await openSaveDialog();
  expect(within(dialog).queryByText(NOT_SAVED_NOTE)).not.toBeInTheDocument();
});
it("says a caller number list isn't saved with a template (F24)", async () => {
  mockCatalog(); mockReport(makeReportResult());
  mockTemplateList({ mine: [], shared: [], share_options: null, can_build: true });
  const { user } = renderReport("/reports/call_detail", makeMe("manager"));
  await user.click(await screen.findByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Caller numbers" }));
  await user.type(screen.getByLabelText("Paste numbers, one per line"), "0501234567");
  await user.click(screen.getByRole("button", { name: "Apply" }));
  await user.click(await screen.findByRole("button", { name: "Save as template" }));
  const dialog = screen.getByRole("dialog", { name: "Save as template" });
  expect(within(dialog).getByText(NOT_SAVED_NOTE)).toBeInTheDocument();
});
it("offers no sharing to someone who can't share", async () => {
  const { dialog } = await openSaveDialog();
  expect(within(dialog).queryByRole("group", { name: "Roles" })).not.toBeInTheDocument();
  expect(within(dialog).queryByRole("group", { name: "Departments" })).not.toBeInTheDocument();
});
it("offers roles and departments to someone who can share", async () => {
  const { user, dialog } = await openSaveDialog(makeMe("owner"), SALES);
  const saved = mockTemplateSave(makeTemplate({ id: 21 }));
  expect(await within(dialog).findByText("Everyone it's shared with sees only the calls their own access allows.")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText("Name"), "Sales week");
  await user.click(within(within(dialog).getByRole("group", { name: "Roles" })).getByRole("checkbox", { name: "Manager" }));
  await user.click(within(within(dialog).getByRole("group", { name: "Departments" })).getByRole("checkbox", { name: "Sales" }));
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  await waitFor(() => expect(saved).toHaveLength(1));
  expect(saved[0]).toMatchObject({ shares: { roles: [3], departments: ["sales"] } });
});
it("leaves out a group with nothing to choose", async () => {
  const { dialog } = await openSaveDialog(makeMe("owner"), { roles: [], departments: SALES.departments });
  expect(await within(dialog).findByRole("group", { name: "Departments" })).toBeInTheDocument();
  expect(within(dialog).queryByRole("group", { name: "Roles" })).not.toBeInTheDocument();
});
it("saves once when Save is pressed twice", async () => {
  const { user, router, dialog } = await openSaveDialog();
  const saved = mockTemplateSave(makeTemplate({ id: 21 }), { delayMs: 300 });
  await user.type(within(dialog).getByLabelText("Name"), "Today's calls");
  // Two submits with no render between them, so the disabled button can't be what stops the second.
  const form = dialog.querySelector("form")!;
  await act(async () => {
    fireEvent.submit(form);
    fireEvent.submit(form);
  });
  await waitFor(() => expect(saved).toHaveLength(1));
  expect(router.state.location.pathname).toBe("/reports/call_detail"); // asserted before it navigates away
  await waitFor(() => expect(router.state.location.pathname).toBe("/reports/t/21"));
  expect(saved).toHaveLength(1);
});
it("asks for a name before saving", async () => {
  const { user, dialog } = await openSaveDialog();
  const saved = mockTemplateSave();
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  expect(await within(dialog).findByText("Give the template a name.")).toBeInTheDocument();
  expect(saved).toHaveLength(0);
});
it("shows a refused name under the field and focuses it", async () => {
  const { user, dialog } = await openSaveDialog();
  mockTemplateSave({ status: 422, detail: [{ loc: ["body", "name"], msg: "Value error, Take the control characters out of the name." }] });
  await user.type(within(dialog).getByLabelText("Name"), "Weekly");
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  expect(await within(dialog).findByText(/Take the control characters out of the name/)).toBeInTheDocument();
  expect(within(dialog).getByLabelText("Name")).toHaveFocus();
});
it("shows any other refusal above the buttons", async () => {
  const { user, dialog } = await openSaveDialog(makeMe("owner"), SALES);
  mockTemplateSave({ status: 409, detail: "Everyone you picked has since lost access." });
  await user.type(within(dialog).getByLabelText("Name"), "Weekly");
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("Everyone you picked has since lost access.");
});
it("has no Save as template without Build and save reports", async () => {
  mockCatalog(); mockReport(makeReportResult());
  renderReport("/reports/call_detail?range=today", withCaps(makeMe("manager"), { remove: ["reports.build"] }));
  expect(await screen.findByRole("button", { name: "Print" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save as template" })).not.toBeInTheDocument();
});
it("an operator on one organisation saves into it, can share there, and opens it in that organisation", async () => {
  const asked = mockTemplateList({ mine: [], shared: [], share_options: SALES, can_build: true });
  mockCatalog(); mockReport(makeReportResult());
  const { user, router } = renderReport("/reports/call_detail?range=today&tenant_id=7", operator());
  await user.click(await screen.findByRole("button", { name: "Save as template" }));
  const saved = mockTemplateSave(makeTemplate({ id: 21, tenant_id: 7 }));
  const dialog = screen.getByRole("dialog", { name: "Save as template" });
  expect(await within(dialog).findByRole("group", { name: "Roles" })).toBeInTheDocument();
  expect(asked.at(-1)?.get("tenant_id")).toBe("7");
  await user.type(within(dialog).getByLabelText("Name"), "Org seven");
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  await waitFor(() => expect(saved).toHaveLength(1));
  await waitFor(() => expect(router.state.location.pathname).toBe("/reports/t/21"));
  expect(router.state.location.search).toBe("?tenant_id=7");
});
it("an operator on all organisations is told it will be private, and offered no sharing", async () => {
  const { dialog } = await openSaveDialog(operator(), null);
  expect(within(dialog).getByText("Templates saved across all organisations are private.")).toBeInTheDocument();
  expect(within(dialog).queryByRole("group", { name: "Roles" })).not.toBeInTheDocument();
});
it("clones a template into a private copy and opens it", async () => {
  mockCatalog(); mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", is_owner: false, can_manage: false }));
  mockTemplateRun(makeReportResult());
  const cloned = mockTemplateClone(makeTemplate({ id: 22, name: "Copy of Weekly sales" }));
  const { user, router } = renderRoutes(templateRoutes, { path: "/reports/t/12", me: makeMe("manager") });
  await user.click(await screen.findByRole("button", { name: "Clone…" }));
  const dialog = screen.getByRole("dialog", { name: "Clone template" });
  expect(within(dialog).getByLabelText("Name")).toHaveValue("Copy of Weekly sales");
  await user.click(within(dialog).getByRole("button", { name: "Clone" }));
  await waitFor(() => expect(cloned).toHaveLength(1));
  expect(cloned[0]).toEqual({ name: "Copy of Weekly sales" });
  await waitFor(() => expect(router.state.location.pathname).toBe("/reports/t/22"));
});
it("cuts the copy's name to 80 characters", async () => {
  mockCatalog(); mockTemplate(makeTemplate({ name: "x".repeat(80), is_owner: false, can_manage: false }));
  mockTemplateRun(makeReportResult());
  const { user } = renderRoutes(templateRoutes, { path: "/reports/t/12", me: makeMe("manager") });
  await user.click(await screen.findByRole("button", { name: "Clone…" }));
  expect(within(screen.getByRole("dialog")).getByLabelText("Name")).toHaveValue(`Copy of ${"x".repeat(72)}`);
});
it("has no Clone without Build and save reports", async () => {
  mockCatalog(); mockTemplate(makeTemplate({ is_owner: false, can_manage: false }));
  mockTemplateRun(makeReportResult());
  renderRoutes(templateRoutes, { path: "/reports/t/12", me: withCaps(makeMe("manager"), { remove: ["reports.build"] }) });
  await screen.findByText("Clone this template to change its filters.");
  expect(screen.queryByRole("button", { name: "Clone…" })).not.toBeInTheDocument();
});
it("changes who a template is shared with", async () => {
  mockCatalog();
  mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", can_manage: true, shares: { roles: [3], departments: [] } }));
  mockTemplateList({ mine: [], shared: [], can_build: true, share_options: SALES });
  mockTemplateRun(makeReportResult());
  const shared = mockTemplateShare(makeTemplate({ id: 12, shares: { roles: [], departments: ["sales"] } }));
  const { user } = renderRoutes(templateRoutes, { path: "/reports/t/12", me: makeMe("owner") });
  await user.click(await screen.findByRole("button", { name: "Share…" }));
  const dialog = screen.getByRole("dialog", { name: "Share Weekly sales" });
  const manager = within(dialog).getByRole("checkbox", { name: "Manager" });
  expect(manager).toBeChecked();
  await user.click(manager);
  await user.click(within(dialog).getByRole("checkbox", { name: "Sales" }));
  await user.click(within(dialog).getByRole("button", { name: "Save sharing" }));
  await waitFor(() => expect(shared).toHaveLength(1));
  expect(shared[0]).toEqual({ roles: [], departments: ["sales"] });
  expect(await screen.findByRole("status")).toHaveTextContent("Sharing saved");
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});
it("has no Share in the all-organisations view, where there is nothing to share with", async () => {
  mockCatalog(); mockTemplate(makeTemplate({ can_manage: true }));
  const asked = mockTemplateList({ mine: [], shared: [], can_build: true, share_options: null });
  mockTemplateRun(makeReportResult());
  renderRoutes(templateRoutes, { path: "/reports/t/12", me: operator() });
  await screen.findByRole("button", { name: "Delete template…" });
  await waitFor(() => expect(asked).toHaveLength(1)); // the options have been asked for and came back empty
  await waitFor(() => expect(screen.getByRole("button", { name: "Delete template…" })).toBeEnabled());
  expect(screen.queryByRole("button", { name: "Share…" })).not.toBeInTheDocument();
});
it("counts characters, not UTF-16 units: 80 emoji are accepted", async () => {
  const { user, dialog } = await openSaveDialog();
  const saved = mockTemplateSave(makeTemplate({ id: 21 }));
  const emoji = "😀".repeat(80); // 160 UTF-16 units, 80 characters: the server accepts it
  fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: emoji } });
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  await waitFor(() => expect(saved).toHaveLength(1));
  expect(saved[0]).toMatchObject({ name: emoji });
});
it("refuses 81 emoji", async () => {
  const { user, dialog } = await openSaveDialog();
  const saved = mockTemplateSave(makeTemplate({ id: 21 }));
  fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "😀".repeat(81) } });
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  expect(await within(dialog).findByText("Use 80 characters or fewer.")).toBeInTheDocument();
  expect(saved).toHaveLength(0);
});
it("clones a template named with 80 emoji under a default name the form accepts", async () => {
  mockCatalog(); mockTemplate(makeTemplate({ id: 12, name: "😀".repeat(80), is_owner: false, can_manage: false }));
  mockTemplateRun(makeReportResult());
  const cloned = mockTemplateClone(makeTemplate({ id: 22 }));
  const { user } = renderRoutes([...templateRoutes, { path: "/reports/t/22", element: <p>Copy opened</p> }],
    { path: "/reports/t/12", me: makeMe("manager") });
  await user.click(await screen.findByRole("button", { name: "Clone…" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByLabelText("Name")).toHaveValue(`Copy of ${"😀".repeat(72)}`);
  await user.click(within(dialog).getByRole("button", { name: "Clone" }));
  await waitFor(() => expect(cloned).toHaveLength(1));
});
it("notes shares the person can't change, and sends back only what they can choose", async () => {
  mockCatalog();
  mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", can_manage: true, has_other_shares: true,
    shares: { roles: [], departments: ["sales"] } }));
  mockTemplateList({ mine: [], shared: [], can_build: true, share_options: { roles: [], departments: [{ key: "sales", label: "Sales" }] } });
  mockTemplateRun(makeReportResult());
  const shared = mockTemplateShare(makeTemplate({ id: 12 }));
  const { user } = renderRoutes(templateRoutes, { path: "/reports/t/12", me: makeMe("owner") });
  await user.click(await screen.findByRole("button", { name: "Share…" }));
  const dialog = screen.getByRole("dialog", { name: "Share Weekly sales" });
  expect(within(dialog).getByText("Also shared with others you can't change.")).toBeInTheDocument();
  expect(within(dialog).getByRole("checkbox", { name: "Sales" })).toBeChecked();
  await user.click(within(dialog).getByRole("button", { name: "Save sharing" }));
  await waitFor(() => expect(shared).toHaveLength(1));
  expect(shared[0]).toEqual({ roles: [], departments: ["sales"] }); // the server keeps the rest
});
it("has no such note when every share is one the person can choose", async () => {
  mockCatalog();
  mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", can_manage: true, shares: { roles: [3], departments: [] } }));
  mockTemplateList({ mine: [], shared: [], can_build: true, share_options: SALES });
  mockTemplateRun(makeReportResult());
  const { user } = renderRoutes(templateRoutes, { path: "/reports/t/12", me: makeMe("owner") });
  await user.click(await screen.findByRole("button", { name: "Share…" }));
  expect(screen.queryByText("Also shared with others you can't change.")).not.toBeInTheDocument();
});
