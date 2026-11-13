import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { server, testFile } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { Tenant, TenantUpdate, WaitingAudio, WaitingFile } from "@/types/api";
import { formPageRoutes } from "../page-routes";
import { valuesFrom, waitingSetting } from "../settings-form";
import { SettingsLayout } from "../SettingsLayout";

const routes: RouteObject[] = [{ path: "/settings", element: <SettingsLayout />, children: formPageRoutes() }];

const jingle: WaitingFile = {
  id: 3, kind: "music", name: "Jingle.mp3", duration_ms: 65_000, rights_confirmed: true, uploaded_by: "a@acme.test",
  created_at: "2026-11-01T09:00:00", in_use: false,
};
const thanks: WaitingFile = { ...jingle, id: 4, kind: "message", name: "Thanks.wav", duration_ms: 4_000 };

function mockApi({ tenant = makeTenant(), files = [jingle, thanks] }: { tenant?: Tenant; files?: WaitingFile[] } = {}) {
  const puts: TenantUpdate[] = [];
  const uploads: FormData[] = [];
  const audio: WaitingAudio = {
    files, tracks: [], formats: ["mp3", "wav", "m4a", "ogg"], max_bytes: 20 * 1024 * 1024, max_seconds: 600,
    message_max_seconds: 60, unrecorded: [],
  };
  server.use(
    http.get("/api/tenants", () => HttpResponse.json([tenant])),
    http.get("/api/tenants/:id", () => HttpResponse.json(tenant)),
    http.get("/api/tenants/:id/ai-notice", () =>
      HttpResponse.json({ enabled: true, text: "Hello.", is_default: true, audio_ready: true, problem: null }),
    ),
    http.get("/api/tenants/:id/waiting-audio", () => HttpResponse.json(audio)),
    http.put("/api/tenants/:id", async ({ request }) => {
      const body = (await request.json()) as TenantUpdate;
      puts.push(body);
      return HttpResponse.json({ ...tenant, ...body });
    }),
    http.post("/api/tenants/:id/waiting-audio/files", async ({ request }) => {
      uploads.push(await request.formData());
      return HttpResponse.json({ ...jingle, id: 9, name: "New.wav" }, { status: 201 });
    }),
  );
  return { puts, uploads };
}

const render = (page: string, me = makeMe("admin")) => renderRoutes(routes, { me, path: `/settings/${page}` });

describe("the waiting audio setting", () => {
  it("round-trips the saved choice, messages and departments", () => {
    const tenant = makeTenant({
      waiting_audio: {
        default: { source: "music", track: "ambient", file_id: null, message_every: 30,
          messages: [{ text: "Thanks for waiting." }, { file_id: 4 }] },
        departments: { billing: { source: "custom", track: null, file_id: 3, messages: false } },
      },
    });
    const values = valuesFrom(tenant);
    expect(values.waiting_departments).toEqual({ billing: { audio: "custom:3", messages: false } });
    expect(waitingSetting(values)).toEqual(tenant.waiting_audio);
  });

  it("leaves out a department that isn't being saved", () => {
    const values = { ...valuesFrom(makeTenant()), waiting_departments: { gone: { audio: "silence", messages: true } } };
    expect(waitingSetting(values).departments).toEqual({});
  });
});

describe("Waiting audio page", () => {
  it("offers the four choices, and saves built-in music with a typed message", async () => {
    const { puts } = mockApi();
    const { user } = render("waiting-audio");

    const choices = await screen.findByRole("group", { name: "What callers hear" });
    for (const name of ["Hold tone", "Built-in music", "Your own audio", "Silence"]) {
      expect(within(choices).getByRole("radio", { name: new RegExp(`^${name}`) })).toBeInTheDocument();
    }
    expect(within(choices).getByRole("radio", { name: /^Hold tone/ })).toBeChecked();
    expect(screen.getByRole("button", { name: "Play the hold tone" })).toBeInTheDocument();

    await user.click(within(choices).getByRole("radio", { name: /^Built-in music/ }));
    await user.click(screen.getByRole("radio", { name: "Soft acoustic" }));
    expect(screen.getByRole("button", { name: "Play Soft acoustic" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add a typed message" }));
    await user.type(screen.getByRole("textbox", { name: "Message 1: words" }), "Thanks for waiting.");
    await user.clear(screen.getByRole("textbox", { name: "Play a message every" }));
    await user.type(screen.getByRole("textbox", { name: "Play a message every" }), "30");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]!.waiting_audio).toEqual({
      default: { source: "music", track: "soft-acoustic", file_id: null, message_every: 30,
        messages: [{ text: "Thanks for waiting." }] },
      departments: {},
    });
  });

  it("the tracks open below the four choices, so the chosen one stays where it was clicked", async () => {
    mockApi();
    const { user } = render("waiting-audio");
    const choices = await screen.findByRole("group", { name: "What callers hear" });
    await user.click(within(choices).getByRole("radio", { name: /^Built-in music/ }));
    const silence = within(choices).getByRole("radio", { name: /^Silence/ });
    const tracks = screen.getByRole("group", { name: "Track" });
    expect(silence.compareDocumentPosition(tracks) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("warns about silence, and asks for an upload before saving your own audio", async () => {
    const { puts } = mockApi({ files: [] });
    const { user } = render("waiting-audio");

    const choices = await screen.findByRole("group", { name: "What callers hear" });
    await user.click(within(choices).getByRole("radio", { name: /^Silence/ }));
    expect(screen.getByText(/Callers may think they've been cut off/)).toBeInTheDocument();

    await user.click(within(choices).getByRole("radio", { name: /^Your own audio/ }));
    expect(screen.getByText(/No music uploaded yet/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Choose an upload, or upload a file first.")).toBeInTheDocument();
    expect(puts).toHaveLength(0);
  });

  it("uploads only with the rights confirmation, and says what it's for", async () => {
    const { uploads } = mockApi();
    const { user } = render("waiting-audio");

    const card = await screen.findByRole("region", { name: "Uploads" });
    await user.upload(within(card).getByLabelText("File"), testFile(["RIFF"], "hold.wav", "audio/wav"));
    const upload = within(card).getByRole("button", { name: "Upload" });
    expect(upload).toHaveAttribute("aria-disabled", "true");
    await user.click(upload);
    expect(uploads).toHaveLength(0);

    await user.click(within(card).getByRole("radio", { name: /A message/ }));
    await user.click(within(card).getByRole("checkbox", { name: "I have the rights to use this audio on calls" }));
    await user.click(within(card).getByRole("button", { name: "Upload" }));
    await waitFor(() => expect(uploads).toHaveLength(1));
    expect(uploads[0]!.get("kind")).toBe("message");
    expect(uploads[0]!.get("rights_confirmed")).toBe("true");
    expect(within(card).getByRole("list", { name: "Uploaded audio" })).toHaveTextContent("Jingle.mp3");
    expect(within(card).getByText(/1:05/)).toBeInTheDocument();
  });

  it("lets a department play its own", async () => {
    const { puts } = mockApi();
    const { user } = render("departments");

    const card = await screen.findByRole("region", { name: "Waiting audio by department" });
    await user.selectOptions(within(card).getByRole("combobox", { name: "billing" }), "music:calm-piano");
    await user.click(within(card).getByRole("checkbox", { name: "Play the waiting messages between it" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]!.waiting_audio?.departments).toEqual({
      billing: { source: "music", track: "calm-piano", file_id: null, messages: false },
    });
  });

  it("isn't on the menu without Edit reception settings", async () => {
    mockApi();
    render("departments", makeMe("manager"));
    await screen.findByRole("heading", { level: 1, name: "Departments" });
    expect(screen.queryByRole("region", { name: "Waiting audio by department" })).not.toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Settings" });
    expect(within(nav).queryByRole("link", { name: "Waiting audio", hidden: true })).not.toBeInTheDocument();
  });
});
