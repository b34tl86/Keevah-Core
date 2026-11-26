import { useEffect } from "react";
import { useLocation } from "react-router";

export const HIGHLIGHT_MS = 2000;
/** Pages draw their fields once their data arrives; stop waiting for an id after this. */
const WAIT_MS = 10_000;
const FIELD = "input, textarea, select, button";

/** What to focus for the element an address names: a form control, a radio group's chosen option, or nothing. */
function focusTarget(el: HTMLElement): HTMLElement | null {
  if (el.getAttribute("role") === "radiogroup") {
    return el.querySelector<HTMLElement>("[role='radio'][aria-checked='true']") ?? el.querySelector<HTMLElement>("[role='radio']");
  }
  return el.matches(FIELD) ? el : null;
}

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

/**
 * Opens the page at the element the address's #hash names, once the page has drawn it, as links from the setup
 * checklist ("/settings/phone-system#pbx") and the settings search ("…#call-ring_seconds") expect. A section is scrolled
 * to its top. A field is brought to the middle of the screen, focused without a second scroll (which jumps on
 * phones) and its group ringed for a moment, so the eye finds it. In-app navigation does none of this by itself,
 * and the shell scrolls each new page to the top, so this waits until after that.
 */
export function useScrollToHash() {
  const { hash, key } = useLocation();
  useEffect(() => {
    if (hash.length < 2) return;
    let id: string;
    try {
      id = decodeURIComponent(hash.slice(1));
    } catch {
      return; // a malformed address: stay at the top
    }
    let observer: MutationObserver | undefined;
    let giveUp: ReturnType<typeof setTimeout> | undefined;
    let opening: ReturnType<typeof setTimeout> | undefined;
    let highlighted: HTMLElement | undefined;

    const open = (el: HTMLElement) => {
      const target = focusTarget(el);
      if (!target) {
        el.scrollIntoView({ block: "start" });
        // A section that can take focus (tabindex="-1") gets it, so a keyboard or screen-reader user lands there too.
        if (el.getAttribute("tabindex") === "-1") el.focus({ preventScroll: true });
        return;
      }
      el.scrollIntoView({ block: "center" });
      if (!target.matches(":disabled")) target.focus({ preventScroll: true });
      if (reducedMotion()) return;
      highlighted = el.closest<HTMLElement>("[data-slot='field']") ?? el;
      highlighted.setAttribute("data-search-hit", "");
      const ringed = highlighted;
      setTimeout(() => ringed.removeAttribute("data-search-hit"), HIGHLIGHT_MS);
    };

    const tryOpen = () => {
      const el = document.getElementById(id);
      if (!el) return false;
      observer?.disconnect();
      clearTimeout(giveUp);
      // After the effects of the render that drew it, such as the shell moving focus to the new page.
      opening = setTimeout(() => open(el), 0);
      return true;
    };

    const start = setTimeout(() => {
      if (tryOpen()) return;
      // Not drawn yet (the page is still loading): open it as soon as it is.
      observer = new MutationObserver(() => {
        tryOpen();
      });
      observer.observe(document.body, { childList: true, subtree: true });
      giveUp = setTimeout(() => observer?.disconnect(), WAIT_MS);
    }, 0);

    return () => {
      clearTimeout(start);
      clearTimeout(giveUp);
      clearTimeout(opening);
      observer?.disconnect();
      highlighted?.removeAttribute("data-search-hit");
    };
  }, [hash, key]);
}
