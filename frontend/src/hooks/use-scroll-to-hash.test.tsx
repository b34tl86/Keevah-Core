import { screen, waitFor } from "@testing-library/react";
import { useEffect, useState, type ReactNode } from "react";
import { renderRoutes } from "@/test/render";
import { HIGHLIGHT_MS, useScrollToHash } from "./use-scroll-to-hash";

function Page({ children }: { children: ReactNode }) {
  useScrollToHash();
  return <>{children}</>;
}

/** Draws its children a moment later, as a page does once its data has loaded. */
function Later({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShown(true), 50);
    return () => clearTimeout(timer);
  }, []);
  return shown ? <>{children}</> : <p>Loading…</p>;
}

const renderAt = (path: string, children: ReactNode) =>
  renderRoutes([{ path: "*", element: <Page>{children}</Page> }], { path });

const field = (id: string, props: Record<string, unknown> = {}) => (
  <div data-slot="field" data-testid="group">
    <label htmlFor={id}>Ring a person for</label>
    <input id={id} {...props} />
  </div>
);

describe("useScrollToHash", () => {
  it("scrolls to a section without focusing it", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    renderAt("/settings/reception#pbx", <section id="pbx">PBX</section>);
    await waitFor(() => expect(scroll).toHaveBeenCalledWith({ block: "start" }));
    expect(scroll.mock.contexts[0]).toBe(document.getElementById("pbx"));
    expect(document.activeElement).toBe(document.body);
  });

  it("focuses a field, centred, and highlights its group for a moment", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    const focus = vi.spyOn(HTMLElement.prototype, "focus");
    renderAt("/settings/reception#call-ring_seconds", field("call-ring_seconds"));
    const input = screen.getByLabelText("Ring a person for");
    await waitFor(() => expect(input).toHaveFocus());
    expect(scroll).toHaveBeenCalledWith({ block: "center" });
    expect(focus).toHaveBeenCalledWith({ preventScroll: true });
    expect(screen.getByTestId("group")).toHaveAttribute("data-search-hit");
    await waitFor(() => expect(screen.getByTestId("group")).not.toHaveAttribute("data-search-hit"), {
      timeout: HIGHLIGHT_MS + 1000,
    });
    expect(HIGHLIGHT_MS).toBe(2000);
  });

  it("finds a field drawn after the page", async () => {
    renderAt("/settings/reception#call-ring_seconds", <Later>{field("call-ring_seconds")}</Later>);
    expect(await screen.findByLabelText("Ring a person for")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Ring a person for")).toHaveFocus());
  });

  it("scrolls to a disabled field but leaves focus alone", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    renderAt("/settings/reception#ai-notice", field("ai-notice", { disabled: true }));
    await waitFor(() => expect(scroll).toHaveBeenCalledWith({ block: "center" }));
    expect(screen.getByLabelText("Ring a person for")).not.toHaveFocus();
    expect(screen.getByTestId("group")).toHaveAttribute("data-search-hit");
  });

  it("focuses the chosen option of a radio group", async () => {
    renderAt(
      "/settings/reception#ai-voice",
      <div data-slot="field">
        <div id="ai-voice" role="radiogroup" aria-label="Receptionist voice">
          <div role="radio" aria-checked="false" tabIndex={0}>
            Aoede
          </div>
          <div role="radio" aria-checked="true" tabIndex={0}>
            Kore
          </div>
        </div>
      </div>,
    );
    await waitFor(() => expect(screen.getByRole("radio", { name: "Kore" })).toHaveFocus());
  });

  it("leaves the highlight out when motion is reduced", async () => {
    vi.spyOn(window, "matchMedia").mockImplementation(
      (query: string) => ({ matches: query.includes("reduce"), media: query, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList,
    );
    renderAt("/settings/reception#call-ring_seconds", field("call-ring_seconds"));
    await waitFor(() => expect(screen.getByLabelText("Ring a person for")).toHaveFocus());
    expect(screen.getByTestId("group")).not.toHaveAttribute("data-search-hit");
  });

  it("does nothing for an address without a hash, or a malformed one", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    renderAt("/settings/reception#%E0%A4%A", <section id="pbx">PBX</section>);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(scroll).not.toHaveBeenCalled();
  });
});
