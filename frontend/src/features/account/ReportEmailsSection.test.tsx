import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { ReportEmail } from "@/features/reports/schedules/types";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { ReportEmailsSection } from "./ReportEmailsSection";

const ROW: ReportEmail = {
  id: 7,
  organisation: "Harbourline",
  template_name: "Weekly calls",
  every: "week",
  at: "08:00",
  weekday: 0,
  monthday: 1,
  owner_name: "Ann Lee",
};

function mockEmails(rows: ReportEmail[]) {
  let current = rows;
  const deleted: string[] = [];
  server.use(
    http.get("/auth/report-emails", () => HttpResponse.json(current)),
    http.delete("/auth/report-emails/:id", ({ params }) => {
      deleted.push(String(params.id));
      current = [];
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return deleted;
}

const render = () => renderPage(<ReportEmailsSection />, { path: "/account", me: makeMe("manager") });

describe("ReportEmailsSection", () => {
  it("lists what is emailed to me", async () => {
    mockEmails([ROW]);
    render();
    expect(
      await screen.findByText("Weekly calls · Weekly on Monday at 08:00 · from Ann Lee · Harbourline"),
    ).toBeInTheDocument();
    expect(screen.getByText("Reports someone set up to email you. Stop any you don't want.")).toBeInTheDocument();
  });

  it("asks first, starting on Cancel, then stops it and the row goes", async () => {
    const deleted = mockEmails([ROW]);
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Stop getting Weekly calls" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Stop getting Weekly calls" });
    expect(dialog).toHaveTextContent("Ann Lee can add you again.");
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(deleted).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Stop getting it" }));
    await waitFor(() => expect(deleted).toEqual(["7"]));
    expect(await screen.findByText("No reports are emailed to you.")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("treats a row that is already gone as stopped: the dialog closes and the list refreshes", async () => {
    let gone = false;
    server.use(
      http.get("/auth/report-emails", () => HttpResponse.json(gone ? [] : [ROW])),
      http.delete("/auth/report-emails/:id", () => {
        gone = true;
        return HttpResponse.json({ detail: "Not found" }, { status: 404 });
      }),
    );
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Stop getting Weekly calls" }));
    await user.click(await screen.findByRole("button", { name: "Stop getting it" }));
    expect(await screen.findByText("No reports are emailed to you.")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("keeps the dialog open and shows any other failure above the buttons", async () => {
    server.use(
      http.get("/auth/report-emails", () => HttpResponse.json([ROW])),
      http.delete("/auth/report-emails/:id", () => HttpResponse.json({ detail: "Something broke" }, { status: 500 })),
    );
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Stop getting Weekly calls" }));
    await user.click(await screen.findByRole("button", { name: "Stop getting it" }));
    expect(await screen.findByText("Something broke")).toBeInTheDocument();
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });

  it("says so when nothing is emailed to me", async () => {
    mockEmails([]);
    render();
    expect(await screen.findByText("No reports are emailed to you.")).toBeInTheDocument();
  });
});
