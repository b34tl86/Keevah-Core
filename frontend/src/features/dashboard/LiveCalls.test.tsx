// Issue #42: a frustrated or stuck caller shows Needs attention on the live call card, in words, with the reason.
import { screen, within } from "@testing-library/react";
import { useState } from "react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { LiveCall } from "@/types/api";
import { LiveCalls } from "./LiveCalls";

const CALM: LiveCall = {
  call_uuid: "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60",
  tenant_id: 7,
  caller_name: "Calm Caller",
  status: "in_progress",
  started_at: "2026-11-09T10:00:00",
};
const UPSET: LiveCall = {
  ...CALM,
  call_uuid: "5f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f61",
  caller_name: "Upset Caller",
  needs_attention: true,
  attention_reason: "Asked for a person",
};

function renderCard(calls: LiveCall[]) {
  server.use(
    http.get("/api/live-calls/options", () =>
      HttpResponse.json({
        allow_live_transfer: true,
        can_send_to_fallback: true,
        fallback_extension: "100",
        can_take: true,
        extension: "204",
      }),
    ),
  );
  return renderPage(<LiveCalls calls={calls} liveCount={calls.length} summarizingCalls={new Map()} status="live" />, {
    me: makeMe("receptionist"),
  });
}

describe("Live calls: a saved contact's company", () => {
  const context = (company: string | null) =>
    http.get("/api/live-calls/context", () =>
      HttpResponse.json({
        [CALM.call_uuid]: { contact_name: "Calm Caller", contact_company: company, calls_this_week: null, open_messages: null },
      }),
    );

  it("shows the contact's company under the caller once the card is mounted", async () => {
    server.use(context("Weber GmbH"));
    renderCard([CALM]);
    expect(await screen.findByText("Weber GmbH")).toBeInTheDocument();
  });

  it("prefers the company the caller gave on this call", async () => {
    server.use(context("Weber GmbH"));
    renderCard([{ ...CALM, caller_company: "Own Co" }]);
    expect(await screen.findByText(/Own Co/)).toBeInTheDocument();
    expect(screen.queryByText(/Weber GmbH/)).not.toBeInTheDocument();
  });

  it("asks for nothing while no call is live", async () => {
    let asked = 0;
    server.use(http.get("/api/live-calls/context", () => ((asked += 1), HttpResponse.json({}))));
    renderCard([]);
    await screen.findByText("No calls in progress.");
    expect(asked).toBe(0);
  });
});

describe("Live calls: Needs attention", () => {
  it("says it in words, with the reason, only on the call that needs it", () => {
    renderCard([CALM, UPSET]);
    const upset = screen.getByRole("button", { name: /Upset Caller/ });
    expect(within(upset).getByText("Needs attention")).toBeInTheDocument();
    expect(within(upset).getByText("Asked for a person")).toBeInTheDocument();
    const calm = screen.getByRole("button", { name: /Calm Caller/ });
    expect(within(calm).queryByText("Needs attention")).not.toBeInTheDocument();
  });

  it("asks a receptionist to take the call in its dialog", async () => {
    const { user } = renderCard([UPSET]);
    await user.click(screen.getByRole("button", { name: /Upset Caller/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Needs attention")).toBeInTheDocument();
    expect(within(dialog).getByText(/seems frustrated or stuck/)).toBeInTheDocument();
  });
});

describe("Live calls: motion", () => {
  // A caller who comes in after the page opened drops into the list; those already on the line stay still.
  function Harness() {
    const [calls, setCalls] = useState([CALM]);
    return (
      <>
        <button type="button" onClick={() => setCalls([CALM, UPSET])}>
          Ring
        </button>
        <LiveCalls calls={calls} liveCount={calls.length} summarizingCalls={new Map()} status="live" />
      </>
    );
  }

  it("animates only a call that arrives after the list is shown", async () => {
    const { user } = renderPage(<Harness />, { me: makeMe("receptionist") });
    const row = (name: RegExp) => screen.getByRole("button", { name }).closest("li")!;
    expect(row(/Calm Caller/)).not.toHaveClass("board-arrive");
    await user.click(screen.getByRole("button", { name: "Ring" }));
    expect(row(/Upset Caller/)).toHaveClass("board-arrive");
    expect(row(/Calm Caller/)).not.toHaveClass("board-arrive");
  });
});
