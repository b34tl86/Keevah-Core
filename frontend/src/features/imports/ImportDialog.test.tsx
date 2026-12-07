import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server, testFile } from "@/test/msw";
import { renderPage } from "@/test/render";
import { ImportDialog, ImportMenu } from "./ImportDialog";
import type { PreviewResult } from "./api";

const preview: PreviewResult = {
  rows: [
    { line: 2, status: "new", reason: null, values: { Name: "Sales", Extension: "101" } },
    { line: 3, status: "update", reason: null, values: { Name: "Billing", Extension: "102" } },
    { line: 4, status: "same", reason: null, values: { Name: "Support", Extension: "103" } },
    { line: 5, status: "error", reason: "Extension must be digits", values: { Name: "=Bad", Extension: "x" } },
  ],
  counts: { new: 1, update: 1, same: 1, error: 1 },
  over_limit: 0,
};
const columns = ["Name", "Extension"];

function dialog(props: Partial<React.ComponentProps<typeof ImportDialog>> = {}) {
  const onApplied = vi.fn();
  const utils = renderPage(
    <ImportDialog tenantId={7} list="departments" title="Upload departments" columns={columns} onApplied={onApplied} {...props} />,
  );
  return { ...utils, onApplied };
}

async function upload(user: ReturnType<typeof dialog>["user"]) {
  await user.click(screen.getByRole("button", { name: "Upload list" }));
  const input = await screen.findByLabelText(/choose a file/i);
  await user.upload(input, testFile(["Name,Extension\nSales,101\n"], "d.csv", "text/csv"));
}

describe("ImportDialog", () => {
  it("shows the rows and counts after a file is chosen", async () => {
    server.use(http.post("/api/tenants/7/imports/departments/preview", () => HttpResponse.json(preview)));
    const { user } = dialog();
    await upload(user);
    expect(await screen.findByText("1 new · 1 update · 1 no change · 1 error")).toBeInTheDocument();
    expect(screen.getByText("Sales")).toBeInTheDocument();
    expect(screen.getByText("Extension must be digits")).toBeInTheDocument();
    expect(screen.getByText("No change")).toBeInTheDocument();
  });

  it("filters to the error rows with Errors only", async () => {
    server.use(http.post("/api/tenants/7/imports/departments/preview", () => HttpResponse.json(preview)));
    const { user } = dialog();
    await upload(user);
    await screen.findByText("Sales");
    await user.click(screen.getByRole("button", { name: /filter/i }));
    await user.click(await screen.findByRole("checkbox", { name: "Errors only" }));
    expect(screen.queryByText("Sales")).not.toBeInTheDocument();
    expect(screen.getByText("Extension must be digits")).toBeInTheDocument();
    expect(screen.getByText("Showing 1 of 4")).toBeInTheDocument();
  });

  it("sends mode=add for Add new only, then reports and closes", async () => {
    let mode: string | null = null;
    server.use(
      http.post("/api/tenants/7/imports/departments/preview", () => HttpResponse.json(preview)),
      http.post("/api/tenants/7/imports/departments/apply", async ({ request }) => {
        mode = /name="mode"\r?\n\r?\n([^\r\n]*)/.exec(await request.text())?.[1] ?? null;
        return HttpResponse.json({ added: 1, updated: 0, skipped: 2, errors: [] });
      }),
    );
    const { user, onApplied } = dialog();
    await upload(user);
    await screen.findByText("Sales");
    await user.click(screen.getByRole("radio", { name: "Add new only" }));
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(onApplied).toHaveBeenCalled());
    expect(mode).toBe("add");
    expect(await screen.findByText("Added 1, updated 0, skipped 2")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("starts on Add new only", async () => {
    let body = "";
    server.use(
      http.post("/api/tenants/7/imports/departments/preview", () => HttpResponse.json(preview)),
      http.post("/api/tenants/7/imports/departments/apply", async ({ request }) => {
        body = await request.text();
        return HttpResponse.json({ added: 1, updated: 0, skipped: 0, errors: [] });
      }),
    );
    const { user, onApplied } = dialog();
    await upload(user);
    await screen.findByText("Sales");
    expect(screen.getByRole("radio", { name: "Add new only" })).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(onApplied).toHaveBeenCalled());
    expect(/name="mode"\r?\n\r?\n([^\r\n]*)/.exec(body)?.[1]).toBe("add");
  });

  it("keeps the dialog open and lists the rows Apply could not save", async () => {
    server.use(
      http.post("/api/tenants/7/imports/departments/preview", () => HttpResponse.json(preview)),
      http.post("/api/tenants/7/imports/departments/apply", () =>
        HttpResponse.json({ added: 1, updated: 0, skipped: 1, errors: [{ line: 4, reason: "Could not send the invite." }] }),
      ),
    );
    const { user, onApplied } = dialog();
    await upload(user);
    await screen.findByText("Sales");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    expect(await screen.findByText("Line 4: Could not send the invite.")).toBeInTheDocument();
    expect(screen.getByText("Added 1, updated 0, skipped 1")).toBeInTheDocument();
    expect(onApplied).toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    const footerClose = screen.getAllByRole("button", { name: "Close" }).find((b) => b.getAttribute("data-slot") !== "dialog-close");
    await user.click(footerClose!);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("refreshes the lists when Apply fails, since earlier rows may be saved", async () => {
    server.use(
      http.post("/api/tenants/7/imports/members/preview", () => HttpResponse.json(preview)),
      http.post("/api/tenants/7/imports/members/apply", () =>
        HttpResponse.json({ detail: "Something went wrong." }, { status: 500 }),
      ),
    );
    const { user, onApplied } = dialog({ list: "members" });
    await upload(user);
    await screen.findByText("Sales");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(onApplied).toHaveBeenCalled());
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("a new file clears the last results and brings Apply back", async () => {
    server.use(
      http.post("/api/tenants/7/imports/departments/preview", () => HttpResponse.json(preview)),
      http.post("/api/tenants/7/imports/departments/apply", () =>
        HttpResponse.json({ added: 0, updated: 0, skipped: 1, errors: [{ line: 4, reason: "Could not send the invite." }] }),
      ),
    );
    const { user } = dialog();
    await upload(user);
    await screen.findByText("Sales");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await screen.findByText("Line 4: Could not send the invite.");
    expect(screen.queryByRole("button", { name: "Apply" })).not.toBeInTheDocument();
    await user.upload(screen.getByLabelText(/choose a file/i), testFile(["Name,Extension B,1"], "e.csv", "text/csv"));
    expect(await screen.findByRole("button", { name: "Apply" })).toBeEnabled();
    expect(screen.queryByText("Line 4: Could not send the invite.")).not.toBeInTheDocument();
  });

  it("disables Apply when nothing would change", async () => {
    server.use(
      http.post("/api/tenants/7/imports/departments/preview", () =>
        HttpResponse.json({ ...preview, rows: [preview.rows[2]], counts: { new: 0, update: 0, same: 1, error: 0 } }),
      ),
    );
    const { user } = dialog();
    await upload(user);
    await screen.findByText("Support");
    expect(screen.getByRole("button", { name: "Apply" })).toBeDisabled();
  });

  it("shows the server's message when the file is refused", async () => {
    server.use(
      http.post("/api/tenants/7/imports/departments/preview", () =>
        HttpResponse.json({ detail: "The file has no Name column." }, { status: 422 }),
      ),
    );
    const { user } = dialog();
    await upload(user);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("The file has no Name column.")).toBeInTheDocument();
  });

  it("offers the errors download only when there are errors", async () => {
    server.use(http.post("/api/tenants/7/imports/departments/preview", () => HttpResponse.json(preview)));
    const { user } = dialog();
    await upload(user);
    expect(await screen.findByRole("button", { name: "Download rows with errors" })).toBeInTheDocument();
  });

  it("disables Upload and says why", () => {
    dialog({ disabledReason: "Save or discard your changes first." });
    expect(screen.getByRole("button", { name: "Upload list" })).toBeDisabled();
    expect(screen.getByText("Save or discard your changes first.")).toBeInTheDocument();
  });
});

describe("ImportMenu downloads", () => {
  it.each([
    ["Template (CSV)", "template", "csv"],
    ["Template (Excel)", "template", "xlsx"],
    ["Current list (CSV)", "current", "csv"],
    ["Current list (Excel)", "current", "xlsx"],
  ])("%s asks for the right file", async (label, kind, format) => {
    const seen: string[] = [];
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    server.use(
      http.get(`/api/tenants/7/imports/staff/${kind}`, ({ request }) => {
        seen.push(new URL(request.url).searchParams.get("format") ?? "");
        return new HttpResponse("a,b", { headers: { "Content-Type": "text/csv" } });
      }),
    );
    const { user } = renderPage(<ImportMenu tenantId={7} list="staff" />);
    await user.click(screen.getByRole("button", { name: "Download" }));
    await user.click(await screen.findByRole("menuitem", { name: label }));
    await waitFor(() => expect(seen).toEqual([format]));
  });
});

describe("ImportDialog: choosing the same file again", () => {
  it("runs a new preview each time, even for the same file", async () => {
    let previews = 0;
    server.use(
      http.post("/api/tenants/7/imports/departments/preview", () => {
        previews += 1;
        return HttpResponse.json(preview);
      }),
    );
    const { user } = dialog();
    await user.click(screen.getByRole("button", { name: "Upload list" }));
    const input = await screen.findByLabelText(/choose a file/i);
    const file = testFile(["Name,Extension\nSales,101\n"], "d.csv", "text/csv");
    await user.upload(input, file);
    await screen.findByText("Sales");
    expect(previews).toBe(1);
    await user.upload(screen.getByLabelText(/choose a file/i), file);
    await waitFor(() => expect(previews).toBe(2));
  });
});

describe("ImportMenu: shown rows", () => {
  const shown = [
    { Name: "Sales", Extension: "101" },
    { Name: "=Bad", Extension: "102" },
  ];
  let saved: Blob[] = [];
  beforeEach(() => {
    saved = [];
    URL.createObjectURL = vi.fn((b: Blob) => {
      saved.push(b);
      return "blob:x";
    });
    URL.revokeObjectURL = vi.fn();
  });

  it("downloads the rows shown, built in the browser, with the formula prefix", async () => {
    const { user } = renderPage(<ImportMenu tenantId={7} list="departments" shown={shown} />);
    await user.click(screen.getByRole("button", { name: "Download" }));
    await user.click(await screen.findByRole("menuitem", { name: "Shown rows (CSV)" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    const text = await new Promise<string>((resolve) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result));
      r.readAsText(saved[0]!);
    });
    expect(text.replace("\uFEFF", "")).toBe("Name,Extension,Transfer,Notes email\r\nSales,101,,\r\n'=Bad,102,,\r\n");
  });

  it("offers only Shown rows to someone who can't change the list", async () => {
    const { user } = renderPage(<ImportMenu tenantId={7} list="departments" canChange={false} shown={shown} />);
    expect(screen.queryByRole("button", { name: "Upload list" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Download" }));
    expect(await screen.findByRole("menuitem", { name: "Shown rows (CSV)" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Template (CSV)" })).not.toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Current list (CSV)" })).not.toBeInTheDocument();
  });
});
