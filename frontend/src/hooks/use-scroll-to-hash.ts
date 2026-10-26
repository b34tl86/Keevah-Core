import { useEffect } from "react";
import { useLocation } from "react-router";

/**
 * Brings the element the address's #hash names into view once the page has drawn it (`ready`), as a link
 * from the setup checklist ("/settings/reception#pbx") expects. In-app navigation doesn't do this by itself,
 * and the shell scrolls each new page to the top, so this waits until after that.
 */
export function useScrollToHash(ready = true) {
  const { hash, key } = useLocation();
  useEffect(() => {
    if (!ready || hash.length < 2) return;
    let id: string;
    try {
      id = decodeURIComponent(hash.slice(1));
    } catch {
      return; // a malformed address: stay at the top
    }
    const timer = setTimeout(() => document.getElementById(id)?.scrollIntoView({ block: "start" }), 0);
    return () => clearTimeout(timer);
  }, [ready, hash, key]);
}
