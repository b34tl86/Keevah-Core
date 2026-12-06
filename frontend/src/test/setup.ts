import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { toast } from "sonner";
import { afterAll, afterEach, beforeAll } from "vitest";
import { server } from "./msw";

// jsdom lacks these; Radix and the theme/sidebar code touch them.
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;
// The app shell opens the live-calls stream for everyone who may see it; a test that wants calls stubs its own.
class EventSourceStub {
  addEventListener() {}
  close() {}
}
globalThis.EventSource ??= EventSourceStub as unknown as typeof EventSource;
Element.prototype.scrollIntoView ??= () => {};
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.releasePointerCapture ??= () => {};

// Why the swap: in jsdom, FormData and File are jsdom's but fetch is Node's. jsdom's FormData turns a file into
// the text "[object File]" (or Node's fetch fails with a content-length mismatch), so an upload would never reach
// MSW as a file. Node's own FormData behaves as a browser's does with its fetch. Tests make files with testFile()
// from ./msw, a Node File, and read the name back with uploadedFileName().
// Limits: this FormData is not jsdom's, and Node's takes no form, so `new FormData(formElement)` reads only the
// form's named text fields (no files); build an upload with append() instead, as api.upload does. React 19 itself
// calls `new FormData(form, submitter)` when an onSubmit starts a transition (a router navigation from a filter's
// Apply), which threw here before.
const NodeFormData = (
  await new Response("", { headers: { "Content-Type": "application/x-www-form-urlencoded" } }).formData()
).constructor as typeof FormData;
class TestFormData extends NodeFormData {
  constructor(form?: HTMLFormElement) {
    super();
    for (const field of Array.from(form?.elements ?? []) as HTMLInputElement[]) {
      if (!field.name || field.disabled || field.type === "file" || field.type === "submit" || field.type === "button") continue;
      if ((field.type === "checkbox" || field.type === "radio") && !field.checked) continue;
      this.append(field.name, field.value);
    }
  }
}
globalThis.FormData = TestFormData as typeof FormData;

// jsdom lacks HTMLMediaElement play/pause implementation
if (typeof window !== "undefined") {
  if (window.HTMLMediaElement) {
    window.HTMLMediaElement.prototype.play = () => Promise.resolve();
    window.HTMLMediaElement.prototype.pause = () => {};
    window.HTMLMediaElement.prototype.load = () => {};
  }
}

beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => {
  // sonner keeps toasts in a module-level store; without this they reappear in the next test.
  toast.dismiss();
  cleanup();
  server.resetHandlers();
  document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  window.localStorage.clear();
  window.sessionStorage.clear();
});
afterAll(() => server.close());
