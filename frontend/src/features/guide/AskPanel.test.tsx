import { screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it } from "vitest";
import { withCaps } from "@/test/caps";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { resetWidth, setWidth } from "@/test/width";
import type { Me } from "@/types/api";
import { askRequest, BODY_MAX, type AskAnswer, type AskRequest, type Turn } from "./ask-api";
import { GuidePage } from "./GuidePage";

const NOTICE =
  "Your question is sent to Google's Gemini to answer. Don't type caller names, phone numbers or other personal details.";
const UNAVAILABLE = "Help isn't available right now. Try again in a moment.";
const QUESTION = "How do I add a staff member?";
const LAST_LINE = "Press Save when you're done.";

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

describe("Ask for help", () => {
  afterEach(resetWidth);

  it("opens as a dialog from its button, focus in the question box, with the notice always in view", async () => {
    answering(ANSWER);
    const { user, button, dialog, input, log } = await openAsk();
    expect(button).toHaveAttribute("aria-haspopup", "dialog");
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(input).toHaveFocus();
    const notice = within(dialog).getByText(NOTICE);
    expect(notice).toBeVisible();
    // Above the conversation, not in it, so it never scrolls away; and read out with the question box.
    expect(log).not.toContainElement(notice);
    expect(input).toHaveAccessibleDescription(/sent to Google's Gemini/);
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
    expect(within(log).getByRole("link", { name: "Staff directory" })).toHaveAttribute("href", "/about/guide/admin-staff-directory");
    expect(within(log).getByRole("link", { name: "Departments" })).toHaveAttribute("href", "/about/guide/admin-departments");
    expect(within(log).getByRole("link", { name: "Open Staff directory" })).toHaveAttribute("href", "/settings/staff");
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

  it("sends with Enter, keeps Shift+Enter for a new line, and sends nothing empty", async () => {
    const bodies = answering(ANSWER);
    const { user, dialog, input, log } = await openAsk();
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

  it("suggests questions about what the person can use, on an empty conversation, and sends one when chosen", async () => {
    const bodies = answering(ANSWER);
    const { user, dialog, log } = await openAsk();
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
    ["502 Gemini failing", () => HttpResponse.json({ detail: { code: "ai_unavailable", message: UNAVAILABLE } }, { status: 502 }), UNAVAILABLE],
    ["504 Gemini too slow", () => HttpResponse.json({ detail: { code: "timeout", message: UNAVAILABLE } }, { status: 504 }), UNAVAILABLE],
    ["no connection", () => HttpResponse.error(), UNAVAILABLE],
    [
      "403 no access",
      () => HttpResponse.json({ detail: "You don't have permission to do that." }, { status: 403 }),
      "You don't have access to Ask for help.",
    ],
  ];

  it.each(failures)("%s: says so under the question, and Try again sends it again", async (_, fail, copy) => {
    const bodies = answering(fail, ANSWER);
    // A 403 makes the dashboard ask again what the person may do.
    server.use(http.get("/auth/me", () => HttpResponse.json(makeMe("owner"))));
    const { user, dialog, input, log } = await openAsk();
    await user.type(input, `${QUESTION}{Enter}`);
    const alert = await within(dialog).findByRole("alert");
    expect(alert).toHaveTextContent(copy);
    const entry = within(log).getByText(QUESTION).closest("li")!;
    expect(entry).toContainElement(alert);
    await user.click(within(entry).getByRole("button", { name: "Try again" }));
    expect(await within(dialog).findByText(LAST_LINE)).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).toBeNull();
    expect(bodies).toEqual([
      { question: QUESTION, history: [] },
      { question: QUESTION, history: [] },
    ]);
    expect(input).toHaveFocus();
  });

  it("keeps the panel open to say a 403 is a missing permission, though the dashboard has learnt it's gone", async () => {
    const without = withCaps(makeMe("owner"), { remove: ["guide.ask"] });
    answering(() => HttpResponse.json({ detail: "You don't have permission to do that." }, { status: 403 }));
    server.use(http.get("/auth/me", () => HttpResponse.json(without)));
    const { user, dialog, input } = await openAsk();
    await user.type(input, `${QUESTION}{Enter}`);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("You don't have access to Ask for help.");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Ask for help", hidden: true })).toBeNull());
    expect(screen.getByRole("dialog", { name: "Ask for help" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("shows an answer's text as text: no HTML, no links made from it", async () => {
    const text = "<img src=x onerror=alert(1)> See [[page:/x]] or https://example.com/help";
    answering({ answer: text, sources: [], links: [], grounded: true, truncated: false });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, QUESTION, text);
    expect(dialog.querySelector("img")).toBeNull();
    expect(within(log).queryByRole("link")).toBeNull();
  });

  it("only links to the dashboard's own pages", async () => {
    answering({
      ...ANSWER,
      links: [
        { label: "Open Staff directory", to: "/settings/staff" },
        { label: "Open elsewhere", to: "https://example.com" },
        { label: "Open other", to: "//example.com/x" },
      ],
    });
    const { user, dialog, input, log } = await openAsk();
    await askAndWait(user, input, dialog, QUESTION, LAST_LINE);
    expect(within(log).getByRole("link", { name: "Open Staff directory" })).toBeInTheDocument();
    expect(within(log).queryByRole("link", { name: "Open elsewhere" })).toBeNull();
    expect(within(log).queryByRole("link", { name: "Open other" })).toBeNull();
  });

  it("takes at most 500 characters, and counts down near the limit", async () => {
    const { user, dialog, input } = await openAsk();
    expect(input).toHaveAttribute("maxLength", "500");
    await user.click(input);
    await user.paste("a".repeat(399));
    expect(within(dialog).queryByText(/characters? left/)).toBeNull();
    await user.paste("b".repeat(51));
    expect(within(dialog).getByText("50 characters left")).toBeInTheDocument();
    await user.paste("c".repeat(100));
    expect(input).toHaveValue("a".repeat(399) + "b".repeat(51) + "c".repeat(50));
    expect(within(dialog).getByText("0 characters left")).toBeInTheDocument();
    expect(input).toHaveAccessibleDescription(/0 characters left/);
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

  it("shows Thinking… with Stop while it waits; Stop cancels, leaving the question without an answer", async () => {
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
    // The next question can be typed meanwhile, but not sent.
    await user.type(input, "Next one");
    expect(send).toBeDisabled();
    await user.keyboard("{Enter}");
    expect(bodies).toHaveLength(1);
    await user.click(within(log).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(aborted).toBe(true));
    expect(within(log).queryByText("Thinking…")).toBeNull();
    expect(within(log).getByText(QUESTION)).toBeInTheDocument();
    expect(within(log).queryByText(LAST_LINE)).toBeNull();
    expect(within(log).queryByRole("alert")).toBeNull();
    expect(input).toHaveFocus();
    // The unanswered question isn't part of the conversation sent next.
    await user.click(send);
    await within(log).findByText(LAST_LINE);
    expect(bodies[1]).toEqual({ question: "Next one", history: [] });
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
    answering(() => HttpResponse.json({ detail: { code: "ai_unavailable", message: UNAVAILABLE } }, { status: 502 }), {
      ...ANSWER,
      answer: `${word}\n\n1. ${word}`,
    });
    const { user, dialog, input, log } = await openAsk();
    // The sheet's own 3/4 width and 384 px cap give way to the whole width; from 768 px it is a side sheet.
    expect(dialog).toHaveClass("data-[side=right]:w-full", "data-[side=right]:sm:max-w-none", "data-[side=right]:md:max-w-md");
    expect(dialog.className).not.toMatch(/data-\[side=right\]:(w-3\/4|sm:max-w-sm)/);
    const targets = () => [...within(dialog).getAllByRole("button"), ...within(dialog).queryAllByRole("link")];
    const big = (els: HTMLElement[]) => {
      for (const el of els) expect(el.className, el.textContent ?? "").toMatch(/(^|\s)(min-h-11|size-11)(\s|$)/);
    };
    big(targets());
    await user.type(input, `${QUESTION}{Enter}`);
    await within(dialog).findByRole("alert");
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

describe("askRequest", () => {
  const turn = (role: Turn["role"], text: string): Turn => ({ role, text });

  it("trims the question and sends the last six turns, each cut to its first 1,500 characters", () => {
    const turns = Array.from({ length: 8 }, (_, i) => turn(i % 2 ? "assistant" : "user", `${i} ${"y".repeat(1600)}`));
    const body = askRequest("  Why?  ", turns);
    expect(body.question).toBe("Why?");
    expect(body.history.map((t) => t.text[0])).toEqual(["2", "3", "4", "5", "6", "7"]);
    expect(body.history.every((t) => t.text.length === 1500)).toBe(true);
  });

  it("counts characters as the server does, so an emoji is never cut in half", () => {
    const body = askRequest("Q", [turn("assistant", "😀".repeat(1600))]);
    expect(Array.from(body.history[0]!.text)).toHaveLength(1500);
    expect(body.history[0]!.text).toBe("😀".repeat(1500));
  });

  it("drops the oldest turns while the request would be over 40 KB", () => {
    // Each control character is six bytes in JSON ("\u0001"): six such turns are about 54 KB.
    const turns = Array.from({ length: 6 }, (_, i) => turn(i % 2 ? "assistant" : "user", `${i}${"\u0001".repeat(2000)}`));
    const body = askRequest("Why?", turns);
    expect(new TextEncoder().encode(JSON.stringify(body)).length).toBeLessThanOrEqual(BODY_MAX);
    expect(body.history.map((t) => t.text[0])).toEqual(["2", "3", "4", "5"]);
  });
});
