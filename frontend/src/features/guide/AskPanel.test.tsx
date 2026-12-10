import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, renderHook, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { withCaps } from "@/test/caps";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { resetWidth, setWidth } from "@/test/width";
import { THEME_KEYS, themeOf } from "@/theme/themes";
import type { Me } from "@/types/api";
import { askRequest, BODY_MAX, type AskAnswer, type AskRequest, type Turn } from "./ask-api";
import { GuidePage } from "./GuidePage";
import { isPage } from "./safe-href";
import { useConversation } from "./use-conversation";

const NOTICE =
  "Your question is sent to Google's Gemini to answer. Don't type caller names, phone numbers or other personal details.";
const UNAVAILABLE = "Help isn't available right now. Try again in a moment.";
const NO_ACCESS = "You don't have access to Ask for help.";
const QUESTION = "How do I add a staff member?";
const LAST_LINE = "Press Save when you're done.";
const WAIT = "Wait for the answer, then send.";

const ANSWER: AskAnswer = {
  answer: `Open Settings, then Staff directory.\n\n1. Press Add person.\n2. Type their name and extension.\n\n${LAST_LINE}`,
  sources: [
    { title: "Staff directory", anchor: "admin-staff-directory" },
    { title: "Departments", anchor: "admin-departments" },
  ],
  links: [{ label: "Open Staff directory", to: "/settings/staff" }],
  grounded: true,
  truncated: false,
};

const fail502 = () => HttpResponse.json({ detail: { code: "ai_unavailable", message: UNAVAILABLE } }, { status: 502 });

type Reply = AskAnswer | (() => Response);

/** Answers each question with the next reply (the last one again after that), and keeps what each request sent. */
function answering(...replies: Reply[]) {
  const bodies: AskRequest[] = [];
  server.use(
    http.post("/api/guide/ask", async ({ request }) => {
      bodies.push((await request.json()) as AskRequest);
      const reply = replies[Math.min(bodies.length, replies.length) - 1]!;
      return typeof reply === "function" ? reply() : HttpResponse.json(reply);
    }),
  );
  return bodies;
}

/** A question that waits for `release()` (or for the request to be cancelled), then gets `reply`. */
function waiting(reply: AskAnswer = ANSWER) {
  const state = { aborted: false, release: () => {} };
  const gate = new Promise<void>((resolve) => (state.release = resolve));
  server.use(
    http.post("/api/guide/ask", async ({ request }) => {
      request.signal.addEventListener("abort", () => (state.aborted = true));
      await Promise.race([gate, new Promise((r) => request.signal.addEventListener("abort", r))]);
      return HttpResponse.json(reply);
    }),
  );
  return state;
}

async function openAsk(me: Me = makeMe("owner")) {
  const utils = renderPage(<GuidePage />, { path: "/about", me });
  const button = screen.getByRole("button", { name: "Ask for help" });
  await utils.user.click(button);
  const dialog = await screen.findByRole("dialog", { name: "Ask for help" });
  const input = within(dialog).getByRole("textbox", { name: "Your question" });
  return { ...utils, button, dialog, input, log: within(dialog).getByRole("log") };
}

async function askAndWait(user: UserEvent, input: HTMLElement, dialog: HTMLElement, question: string, waitFor: string) {
  await user.type(input, `${question}{Enter}`);
  return within(dialog).findByText(waitFor);
}

const entryOf = (log: HTMLElement, question: string) => within(log).getByText(question).closest("li")!;

describe("Ask for help", () => {
  afterEach(() => {
    resetWidth();
    vi.restoreAllMocks();
  });

  it("opens as a dialog from its button, focus in the question box, the notice always in view and read with the dialog", async () => {
    answering(ANSWER);
    const { user, button, dialog, input, log } = await openAsk();
    expect(button).toHaveAttribute("aria-haspopup", "dialog");
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(input).toHaveFocus();
    const notice = within(dialog).getByText(NOTICE);
    expect(notice).toBeVisible();
    expect(notice).toHaveAttribute("role", "note");
    // A defined token: there is no tone-warning-border.
    expect(notice.className).not.toMatch(/tone-warning-border/);
    expect(notice).toHaveClass("border-tone-warning-fg/30");
    // Above the conversation, not in it, so it never scrolls away; read when the dialog opens, not on every focus.
    expect(log).not.toContainElement(notice);
    expect(dialog).toHaveAccessibleDescription(NOTICE);
    expect(input).not.toHaveAccessibleDescription(/Gemini/);
    await askAndWait(user, input, dialog, QUESTION, LAST_LINE);
    expect(within(dialog).getByText(NOTICE)).toBeVisible();
  });

  it("sends the question and the conversation so far, and shows the answer with its steps, sources and pages", async () => {
    const bodies = answering(ANSWER, { answer: "Yes.", sources: [], links: [], grounded: true, truncated: false });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, `  ${QUESTION}  `, LAST_LINE);
    expect(bodies[0]).toEqual({ question: QUESTION, history: [] });
    expect(input).toHaveValue("");

    // The question, then the answer: plain paragraphs, the numbered lines kept together as steps.
    expect(within(log).getByText(QUESTION)).toBeInTheDocument();
    expect(within(log).getByText("Open Settings, then Staff directory.").tagName).toBe("P");
    expect(within(log).getByText(LAST_LINE).tagName).toBe("P");
    const steps = within(log).getByText("Press Add person.").closest("ol")!;
    expect(within(steps).getAllByRole("listitem").map((li) => li.textContent?.replace(/\s+/g, " ").trim())).toEqual([
      "1. Press Add person.",
      "2. Type their name and extension.",
    ]);

    expect(within(log).getByText("From the manual:")).toBeInTheDocument();
    const source = within(log).getByRole("link", { name: "Staff directory (opens in a new tab)" });
    expect(source).toHaveAttribute("href", "/about/guide/admin-staff-directory");
    // The reading view's link colour: it holds 4.5:1 on the answer's ground in every theme (checked below).
    expect(source).toHaveClass("text-tone-info-fg", "underline");
    // In a new tab, so the conversation (kept only in this page's memory) stays where it is.
    expect(source).toHaveAttribute("target", "_blank");
    expect(source).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(log).getByRole("link", { name: "Departments (opens in a new tab)" })).toHaveAttribute("href", "/about/guide/admin-departments");
    const page = within(log).getByRole("link", { name: "Open Staff directory" });
    expect(page).toHaveAttribute("href", "/settings/staff");
    expect(page).not.toHaveAttribute("target"); // a page of the dashboard opens here, as any page link does
    expect(within(log).queryByText("The answer was cut short; ask a narrower question.")).toBeNull();

    await askAndWait(user, input, dialog, "Can I do it from my phone?", "Yes.");
    expect(bodies[1]).toEqual({
      question: "Can I do it from my phone?",
      history: [
        { role: "user", text: QUESTION },
        { role: "assistant", text: ANSWER.answer },
      ],
    });
  });

  it("keeps numbered steps in a numbered list, a step's points under it, and other points in a bulleted list", async () => {
    answering({
      ...ANSWER,
      answer: "Steps:\n1. Open Call logs.\n2. Press Email to a member.\n   - Caller details\n   - Summary\n3. Press Send email.\nAlso:\n- One point\n• Another point",
    });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, QUESTION, "One point");
    const steps = within(log).getByText("Open Call logs.").closest("ol")!;
    expect(steps.querySelectorAll(":scope > li")).toHaveLength(3);
    const sub = within(log).getByText("Caller details").closest("ul")!;
    expect(steps).toContainElement(sub);
    expect(sub.querySelectorAll(":scope > li")).toHaveLength(2);
    const points = within(log).getByText("One point").closest("ul")!;
    expect(points.closest("ol[role=list]")).toBeNull();
    expect(within(points).getAllByRole("listitem").map((li) => li.textContent?.trim())).toEqual(["•One point", "•Another point"]);
  });

  it("sends with Enter, keeps Shift+Enter for a new line, and sends nothing empty", async () => {
    const bodies = answering(ANSWER);
    const { user, dialog, input, log } = await openAsk();
    expect(input).toHaveAttribute("enterkeyhint", "send");
    const send = within(dialog).getByRole("button", { name: "Send" });
    expect(send).toBeDisabled();
    await user.type(input, "   {Enter}");
    expect(send).toBeDisabled();
    expect(within(log).queryAllByRole("listitem")).toHaveLength(0);
    await user.clear(input);
    await user.type(input, "First line{Shift>}{Enter}{/Shift}second line");
    expect(input).toHaveValue("First line\nsecond line");
    await user.click(send);
    await within(dialog).findByText(LAST_LINE);
    expect(bodies).toEqual([{ question: "First line\nsecond line", history: [] }]);
  });

  it("doesn't send on the Enter that confirms an input method's text (Safari: keyCode 229)", async () => {
    const bodies = answering(ANSWER);
    const { user, input, log } = await openAsk();
    await user.type(input, "にほんご");
    fireEvent.keyDown(input, { key: "Enter", keyCode: 229 });
    fireEvent.keyDown(input, { key: "Enter", keyCode: 13, isComposing: true });
    expect(input).toHaveValue("にほんご");
    expect(within(log).queryAllByRole("listitem")).toHaveLength(0);
    fireEvent.keyDown(input, { key: "Enter", keyCode: 13 });
    await within(log).findByText(LAST_LINE);
    expect(bodies).toEqual([{ question: "にほんご", history: [] }]);
  });

  it("suggests questions about what the person can use, on an empty conversation, and sends one when chosen", async () => {
    const bodies = answering(ANSWER);
    const { user, dialog, input, log } = await openAsk();
    const suggested = () => within(dialog).queryByRole("list", { name: "Suggested questions" });
    expect(within(suggested()!).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "How do I add a staff member?",
      "How do I email a call to a colleague?",
      "How do I change the theme?",
    ]);
    await user.click(within(suggested()!).getByRole("button", { name: "How do I email a call to a colleague?" }));
    await within(dialog).findByText(LAST_LINE);
    expect(bodies).toEqual([{ question: "How do I email a call to a colleague?", history: [] }]);
    expect(within(log).getByText("How do I email a call to a colleague?")).toBeInTheDocument();
    expect(suggested()).toBeNull();
    expect(input).toHaveFocus();
  });

  it("leaves out suggestions about pages the person can't use, keeping the ones anybody can", async () => {
    const suggestions = (dialog: HTMLElement) =>
      within(within(dialog).getByRole("list", { name: "Suggested questions" }))
        .getAllByRole("button")
        .map((b) => b.textContent);
    const staff = await openAsk(makeMe("staff"));
    expect(suggestions(staff.dialog)).toEqual(["How do I change the theme?", "How do I change my password?"]);
    staff.unmount();
    const emailer = await openAsk(withCaps(makeMe("staff"), { add: ["calls.resend_email"] }));
    expect(suggestions(emailer.dialog)).toEqual([
      "How do I email a call to a colleague?",
      "How do I change the theme?",
      "How do I change my password?",
    ]);
  });

  it("shows no sources when the manual doesn't cover the question", async () => {
    answering({
      answer: "The guide doesn't cover that. The closest section is Staff directory.",
      sources: [{ title: "Staff directory", anchor: "admin-staff-directory" }],
      links: [],
      grounded: false,
      truncated: false,
    });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, "What's the weather?", "The guide doesn't cover that. The closest section is Staff directory.");
    expect(within(log).queryByText("From the manual:")).toBeNull();
    expect(within(log).queryByRole("link")).toBeNull();
  });

  it("says when the answer was cut short", async () => {
    answering({ ...ANSWER, truncated: true });
    const { user, dialog, input } = await openAsk();
    await askAndWait(user, input, dialog, QUESTION, LAST_LINE);
    expect(within(dialog).getByText("The answer was cut short; ask a narrower question.")).toBeInTheDocument();
  });

  const failures: [string, () => Response, string][] = [
    [
      "409 no Gemini key",
      () => HttpResponse.json({ detail: { code: "no_key", message: "AI help isn't set up." } }, { status: 409 }),
      "AI help isn't set up. Ask your administrator to add a Gemini key in Settings → AI models.",
    ],
    ["409 for another reason", () => HttpResponse.json({ detail: { code: "other", message: "Something else." } }, { status: 409 }), UNAVAILABLE],
    [
      "429 the person's own limit",
      () => HttpResponse.json({ detail: "Rate limit exceeded. Try again later." }, { status: 429, headers: { "Retry-After": "600" } }),
      "You've asked a lot of questions. Try again in a few minutes.",
    ],
    [
      "429 every slot taken",
      () => HttpResponse.json({ detail: { code: "busy", message: "Lots of people are asking right now." } }, { status: 429 }),
      "Help is busy right now. Try again in a moment.",
    ],
    [
      "413 too much to send",
      () => HttpResponse.json({ detail: "That's too long to send. Start a new conversation and ask again." }, { status: 413 }),
      "That conversation is too long to send. Start a new conversation.",
    ],
    ["502 Gemini failing", fail502, UNAVAILABLE],
    ["504 Gemini too slow", () => HttpResponse.json({ detail: { code: "timeout", message: UNAVAILABLE } }, { status: 504 }), UNAVAILABLE],
    ["no connection", () => HttpResponse.error(), UNAVAILABLE],
  ];

  it.each(failures)("%s: says so under the question, and Try again sends it again", async (_, fail, copy) => {
    const bodies = answering(fail, ANSWER);
    const { user, dialog, input, log } = await openAsk();
    await user.type(input, `${QUESTION}{Enter}`);
    const message = await within(log).findByText(copy);
    const entry = entryOf(log, QUESTION);
    expect(entry).toContainElement(message);
    // Announced once, by the conversation itself: nothing inside it is an alert of its own.
    expect(log.querySelector("[role=alert], [role=status]")).toBeNull();
    await user.click(within(entry).getByRole("button", { name: "Try again" }));
    expect(await within(dialog).findByText(LAST_LINE)).toBeInTheDocument();
    expect(within(dialog).queryByText(copy)).toBeNull();
    expect(bodies).toEqual([
      { question: QUESTION, history: [] },
      { question: QUESTION, history: [] },
    ]);
    expect(input).toHaveFocus();
  });

  it("after a 403 says once that the person has no access, and stops: no box, no Send, no Try again", async () => {
    answering(() => HttpResponse.json({ detail: "You don't have permission to do that." }, { status: 403 }));
    // A 403 makes the dashboard ask again what the person may do.
    server.use(http.get("/auth/me", () => HttpResponse.json(makeMe("owner"))));
    const { user, dialog, input, log } = await openAsk();
    await user.type(input, `${QUESTION}{Enter}`);
    expect(await within(log).findByText(NO_ACCESS)).toBeInTheDocument();
    expect(within(dialog).getAllByText(NO_ACCESS)).toHaveLength(1);
    expect(input).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Send" })).toBeDisabled();
    expect(within(log).queryByRole("button", { name: "Try again" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "New conversation" })).toBeNull();
  });

  it("keeps the panel open to say a 403 is a missing permission, though the dashboard has learnt it's gone", async () => {
    const without = withCaps(makeMe("owner"), { remove: ["guide.ask"] });
    answering(() => HttpResponse.json({ detail: "You don't have permission to do that." }, { status: 403 }));
    server.use(http.get("/auth/me", () => HttpResponse.json(without)));
    const { user, dialog, input, log } = await openAsk();
    await user.type(input, `${QUESTION}{Enter}`);
    expect(await within(log).findByText(NO_ACCESS)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Ask for help", hidden: true })).toBeNull());
    expect(screen.getByRole("dialog", { name: "Ask for help" })).toBe(dialog);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("announces new answers and errors once, and doesn't read the conversation again on reopening", async () => {
    answering(fail502, ANSWER);
    const { user, button, dialog, input, log } = await openAsk();
    await waitFor(() => expect(log).toHaveAttribute("aria-live", "polite"));
    await askAndWait(user, input, dialog, QUESTION, UNAVAILABLE);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    // Reopened, the conversation is there but quiet until it has been put on the screen.
    const frames: FrameRequestCallback[] = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((frame) => frames.push(frame));
    await user.click(button);
    const again = within(await screen.findByRole("dialog", { name: "Ask for help" })).getByRole("log");
    expect(within(again).getByText(UNAVAILABLE)).toBeInTheDocument();
    expect(again).toHaveAttribute("aria-live", "off");
    act(() => frames.splice(0).forEach((frame) => frame(0)));
    expect(again).toHaveAttribute("aria-live", "polite");
  });

  it("shows the person's question and the answer as text: no HTML, no links made from them", async () => {
    const text = "<img src=x onerror=alert(1)> See [[page:/x]] or https://example.com/help";
    answering({ answer: text, sources: [], links: [], grounded: true, truncated: false });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, "<b>bold</b> <img src=y onerror=alert(2)>", text);
    expect(within(log).getByText("<b>bold</b> <img src=y onerror=alert(2)>")).toBeInTheDocument();
    expect(dialog.querySelector("img, b")).toBeNull();
    expect(within(log).queryByRole("link")).toBeNull();
  });

  // What browsers would take off the dashboard: a tab, line break or backslash after the first slash, two slashes,
  // another scheme. The server never sends these; the panel checks anyway, as the reading view does.
  const OFF_SITE = [
    "/\t/evil.example",
    "/\n/evil.example",
    "/\r/evil.example",
    "/\t\\evil.example",
    "/\\evil.example",
    "//evil.example",
    "javascript:alert(1)",
    "https://evil.example/x",
  ];

  it("links only to the dashboard's own pages, checked as the server checks them", async () => {
    answering({
      ...ANSWER,
      links: [{ label: "Open Staff directory", to: "/settings/staff" }, ...OFF_SITE.map((to, i) => ({ label: `Open off-site ${i}`, to }))],
    });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, QUESTION, LAST_LINE);
    expect(within(log).getByRole("link", { name: "Open Staff directory" })).toHaveAttribute("href", "/settings/staff");
    OFF_SITE.forEach((to, i) => expect(within(log).queryByRole("link", { name: `Open off-site ${i}` }), JSON.stringify(to)).toBeNull());
  });

  it("links each source to its section in the reading view, the anchor encoded so it can't lead anywhere else", async () => {
    answering({
      ...ANSWER,
      sources: [
        { title: "Spaced", anchor: "a b#c" },
        { title: "Quoted", anchor: "it's" },
        ...OFF_SITE.map((anchor, i) => ({ title: `Odd ${i}`, anchor })),
      ],
    });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, QUESTION, LAST_LINE);
    expect(within(log).getByRole("link", { name: "Spaced (opens in a new tab)" })).toHaveAttribute("href", "/about/guide/a%20b%23c");
    // A quote isn't safe in an address: the title stays, as words.
    expect(within(log).queryByRole("link", { name: /Quoted/ })).toBeNull();
    expect(within(log).getByText("Quoted")).toBeInTheDocument();
    OFF_SITE.forEach((anchor, i) => {
      const href = within(log).getByRole("link", { name: `Odd ${i} (opens in a new tab)` }).getAttribute("href")!;
      expect(href, JSON.stringify(anchor)).toMatch(/^\/about\/guide\/[^/]+$/);
      expect(isPage(href)).toBe(true);
    });
  });

  it("takes at most 500 characters, and counts down near the limit", async () => {
    const { user, dialog, input } = await openAsk();
    expect(input).toHaveAttribute("maxLength", "500");
    await user.click(input);
    await user.paste("a".repeat(399));
    expect(within(dialog).queryByText(/characters? left/)).toBeNull();
    expect(input).not.toHaveAttribute("aria-describedby");
    await user.paste("b".repeat(51));
    expect(within(dialog).getByText("50 characters left")).toBeInTheDocument();
    await user.paste("c".repeat(100));
    expect(input).toHaveValue("a".repeat(399) + "b".repeat(51) + "c".repeat(50));
    expect(within(dialog).getByText("0 characters left")).toBeInTheDocument();
    expect(input).toHaveAccessibleDescription("0 characters left");
  });

  it("sends the last six turns of the conversation, each cut to its first 1,500 characters", async () => {
    const long = (n: number) => `Answer ${n}. ${"x".repeat(2000)}`;
    const bodies = answering(...[1, 2, 3, 4, 5].map((n) => ({ ...ANSWER, answer: long(n), sources: [], links: [] })));
    const { user, dialog, input } = await openAsk();
    for (const n of [1, 2, 3, 4]) {
      await user.type(input, `Question ${n}{Enter}`);
      await within(dialog).findByText(long(n));
    }
    await user.type(input, "Question 5{Enter}");
    await within(dialog).findByText(long(5));
    expect(bodies[4]).toEqual({
      question: "Question 5",
      history: [2, 3, 4].flatMap((n) => [
        { role: "user", text: `Question ${n}` },
        { role: "assistant", text: long(n).slice(0, 1500) },
      ]),
    });
  });

  it("Try again on an earlier question sends the conversation as it was before that question, and answers it there", async () => {
    const bodies = answering(ANSWER, fail502, { ...ANSWER, answer: "Third." }, { ...ANSWER, answer: "Second, at last." });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, "One", LAST_LINE);
    await askAndWait(user, input, dialog, "Two", UNAVAILABLE);
    await askAndWait(user, input, dialog, "Three", "Third.");
    const one = [{ role: "user", text: "One" }, { role: "assistant", text: ANSWER.answer }];
    expect(bodies[2]).toEqual({ question: "Three", history: one });
    await user.click(within(entryOf(log, "Two")).getByRole("button", { name: "Try again" }));
    expect(await within(entryOf(log, "Two")).findByText("Second, at last.")).toBeInTheDocument();
    expect(bodies[3]).toEqual({ question: "Two", history: one });
  });

  it("starts a new conversation: empty, the suggestions back, and no history sent", async () => {
    const bodies = answering(ANSWER);
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, QUESTION, LAST_LINE);
    expect(within(dialog).queryByRole("list", { name: "Suggested questions" })).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "New conversation" }));
    expect(within(log).queryAllByRole("listitem")).toHaveLength(0);
    expect(within(dialog).getByRole("list", { name: "Suggested questions" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "New conversation" })).toBeNull();
    expect(input).toHaveFocus();
    await askAndWait(user, input, dialog, "Again?", LAST_LINE);
    expect(bodies[1]).toEqual({ question: "Again?", history: [] });
  });

  it("New conversation while a question is on its way cancels it, and its answer never joins the new one", async () => {
    const pending = waiting();
    const { user, dialog, input, log } = await openAsk();
    await user.type(input, `${QUESTION}{Enter}`);
    await within(log).findByText("Thinking…");
    await user.click(within(dialog).getByRole("button", { name: "New conversation" }));
    await waitFor(() => expect(pending.aborted).toBe(true));
    pending.release();
    await new Promise((r) => setTimeout(r, 50));
    expect(within(log).queryAllByRole("listitem")).toHaveLength(0);
    expect(within(dialog).queryByText(LAST_LINE)).toBeNull();
    expect(within(dialog).getByRole("list", { name: "Suggested questions" })).toBeInTheDocument();
  });

  it("leaving the page stops a question on its way", async () => {
    const pending = waiting();
    const { user, input, log, unmount } = await openAsk();
    await user.type(input, `${QUESTION}{Enter}`);
    await within(log).findByText("Thinking…");
    unmount();
    await waitFor(() => expect(pending.aborted).toBe(true));
  });

  it("shows Thinking… with Stop while it waits; the next question can be typed but waits; Stop leaves the question unanswered", async () => {
    const bodies: AskRequest[] = [];
    let aborted = false;
    server.use(
      http.post("/api/guide/ask", async ({ request }) => {
        bodies.push((await request.json()) as AskRequest);
        if (bodies.length > 1) return HttpResponse.json(ANSWER);
        await new Promise<void>((resolve) =>
          request.signal.addEventListener("abort", () => {
            aborted = true;
            resolve();
          }),
        );
        return HttpResponse.json(ANSWER);
      }),
    );
    const { user, dialog, input, log } = await openAsk();
    const send = within(dialog).getByRole("button", { name: "Send" });
    await user.type(input, `${QUESTION}{Enter}`);
    expect(await within(log).findByText("Thinking…")).toBeInTheDocument();
    expect(within(dialog).queryByText(WAIT)).toBeNull();
    // The next question can be typed meanwhile, but Enter does nothing until the answer is in, and says why.
    expect(input).toBeEnabled();
    await user.type(input, "Next one");
    expect(send).toBeDisabled();
    expect(within(dialog).getByText(WAIT)).toBeInTheDocument();
    expect(input).toHaveAccessibleDescription(WAIT);
    await user.keyboard("{Enter}");
    expect(input).toHaveValue("Next one");
    expect(bodies).toHaveLength(1);
    await user.click(within(log).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(aborted).toBe(true));
    expect(within(log).queryByText("Thinking…")).toBeNull();
    expect(within(dialog).queryByText(WAIT)).toBeNull();
    expect(within(log).getByText(QUESTION)).toBeInTheDocument();
    expect(within(log).queryByText(LAST_LINE)).toBeNull();
    expect(input).toHaveFocus();
    // The unanswered question isn't part of the conversation sent next.
    await user.click(send);
    await within(log).findByText(LAST_LINE);
    expect(bodies[1]).toEqual({ question: "Next one", history: [] });
  });

  it("puts focus back in the box when the answer arrives while Stop has it", async () => {
    const pending = waiting();
    const { user, input, log } = await openAsk();
    await user.type(input, `${QUESTION}{Enter}`);
    const stop = await within(log).findByRole("button", { name: "Stop" });
    act(() => stop.focus());
    expect(stop).toHaveFocus();
    pending.release();
    await within(log).findByText(LAST_LINE);
    expect(input).toHaveFocus();
  });

  it("closes with Escape or Close, focus back on Ask for help; the conversation stays while the page is open, never stored", async () => {
    answering(ANSWER);
    const { user, button, dialog, input } = await openAsk();
    await askAndWait(user, input, dialog, QUESTION, LAST_LINE);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(button).toHaveFocus();
    expect(button).toHaveAttribute("aria-expanded", "false");

    await user.click(button);
    const again = await screen.findByRole("dialog", { name: "Ask for help" });
    expect(within(again).getByText(LAST_LINE)).toBeInTheDocument();
    expect(within(again).getByRole("textbox", { name: "Your question" })).toHaveFocus();
    await user.click(within(again).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(button).toHaveFocus();

    const stored: string[] = [];
    for (const storage of [window.localStorage, window.sessionStorage]) {
      for (let i = 0; i < storage.length; i++) stored.push(storage.getItem(storage.key(i)!) ?? "");
    }
    expect(stored.join(" ")).not.toMatch(/staff member|Press Save/);
  });

  it("isn't there without Ask for help", () => {
    renderPage(<GuidePage />, { path: "/about", me: withCaps(makeMe("owner"), { remove: ["guide.ask"] }) });
    expect(screen.queryByRole("button", { name: "Ask for help" })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("fills the screen below 768 px with nothing wider than it, long words wrapping, and 44 px targets", async () => {
    setWidth(390);
    const word = "W".repeat(300);
    answering(fail502, { ...ANSWER, answer: `${word}\n\n1. ${word}` });
    const { user, dialog, input, log } = await openAsk();
    // The sheet's own 3/4 width and 384 px cap give way to the whole width; from 768 px it is a side sheet.
    expect(dialog).toHaveClass("data-[side=right]:w-full", "data-[side=right]:sm:max-w-none", "data-[side=right]:md:max-w-md");
    expect(dialog.className).not.toMatch(/data-\[side=right\]:(w-3\/4|sm:max-w-sm)/);
    // Room for the conversation on a phone: the subtitle waits for 768 px, the notice is compact.
    expect(within(dialog).getByText("Answers come from Keevah's manuals.")).toHaveClass("hidden", "md:block");
    expect(within(dialog).getByText(NOTICE)).toHaveClass("text-xs", "md:text-sm");
    const targets = () => [...within(dialog).getAllByRole("button"), ...within(dialog).queryAllByRole("link")];
    const big = (els: HTMLElement[]) => {
      for (const el of els) expect(el.className, el.textContent ?? "").toMatch(/(^|\s)(min-h-11|size-11)(\s|$)/);
    };
    big(targets());
    await user.type(input, `${QUESTION}{Enter}`);
    await within(log).findByText(UNAVAILABLE);
    big(targets());
    await user.click(within(log).getByRole("button", { name: "Try again" }));
    await within(log).findAllByText(word);
    big(targets());
    for (const el of within(log).getAllByText(word)) expect(el.closest("[class*='overflow-wrap:anywhere']")).not.toBeNull();
    for (const el of dialog.querySelectorAll("*")) {
      expect(el.getAttribute("class") ?? "", el.tagName).not.toMatch(/(^|\s)(w|min-w|basis)-\[\d{3,}(px)?\]/);
    }
  });
});

describe("useConversation", () => {
  it("builds each question's history from the conversation as it is now, not as an earlier render saw it", async () => {
    const bodies = answering(ANSWER, { ...ANSWER, answer: "Second." });
    const { result } = renderHook(() => useConversation());
    // A handler from before the first answer, as one fired between the answer landing and the next render is.
    const ask = result.current.ask;
    await act(() => ask("One"));
    await act(() => ask("Two"));
    expect(bodies[1]).toEqual({
      question: "Two",
      history: [
        { role: "user", text: "One" },
        { role: "assistant", text: ANSWER.answer },
      ],
    });
  });
});

describe("askRequest", () => {
  const turn = (role: Turn["role"], text: string): Turn => ({ role, text });
  const bytes = (body: AskRequest) => new TextEncoder().encode(JSON.stringify(body)).length;

  it("trims the question and sends the last six turns, each cut to its first 1,500 characters", () => {
    const turns = Array.from({ length: 8 }, (_, i) => turn(i % 2 ? "assistant" : "user", `${i} ${"y".repeat(1600)}`));
    const body = askRequest("  Why?  ", turns);
    expect(body.question).toBe("Why?");
    expect(body.history.map((t) => t.text[0])).toEqual(["2", "3", "4", "5", "6", "7"]);
    expect(body.history.every((t) => t.text.length === 1500)).toBe(true);
  });

  it("counts characters as the server does, so an emoji is never cut in half", () => {
    const body = askRequest("Q", [turn("user", "😀".repeat(1600))]);
    expect(Array.from(body.history[0]!.text)).toHaveLength(1500);
    expect(body.history[0]!.text).toBe("😀".repeat(1500));
  });

  it("never starts the history with an answer", () => {
    const body = askRequest("Q", [turn("assistant", "A0"), turn("user", "Q1"), turn("assistant", "A1")]);
    expect(body.history).toEqual([turn("user", "Q1"), turn("assistant", "A1")]);
  });

  it("drops whole question-and-answer pairs, oldest first, while the request is over 40 KB, counted in bytes", () => {
    // Chinese is 3 bytes a character, a control character 6 in JSON: about 9,500 characters, but 42 KB.
    const pair = (n: number) => [turn("user", `${n}${"你".repeat(1499)}`), turn("assistant", `${n}${"\u0001".repeat(1499)}`)];
    const body = askRequest("你".repeat(500), [1, 2, 3].flatMap(pair));
    expect(JSON.stringify(askRequest("你".repeat(500), [1, 2, 3].flatMap(pair).slice(0, 0))).length).toBeLessThan(BODY_MAX);
    expect(bytes(body)).toBeLessThanOrEqual(BODY_MAX);
    expect(body.history.map((t) => `${t.role} ${t.text[0]}`)).toEqual(["user 2", "assistant 2", "user 3", "assistant 3"]);
  });
});

describe("the source links' colour", () => {
  const css = readFileSync(resolve(__dirname, "../../index.css"), "utf8");
  const tokens = (selector: string) => {
    const start = css.indexOf(`${selector} {`);
    const block = css.slice(start, css.indexOf("}", start));
    return Object.fromEntries([...block.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map((m) => [m[1]!, m[2]!]));
  };
  const luminance = (hex: string) => {
    const channel = (i: number) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    };
    return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
  };
  const contrast = (a: string, b: string) => {
    const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
    return (hi + 0.05) / (lo + 0.05);
  };

  // An organisation's Brand changes --primary (and the sidebar), never these two, so the themes are every case.
  it.each(THEME_KEYS.flatMap((key) => (["light", "dark"] as const).map((mode) => [key, mode] as const)))(
    "tone-info-fg on muted is at least 4.5:1 in %s %s",
    (key, mode) => {
      const t = { ...tokens(mode === "light" ? ":root" : ".dark"), ...themeOf(key)[mode] } as Record<string, string>;
      expect(contrast(t["tone-info-fg"]!, t.muted!)).toBeGreaterThanOrEqual(4.5);
    },
  );
});
