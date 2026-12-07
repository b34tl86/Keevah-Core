// While focus is inside an editable list, keep its rows in the order they were in, so a row you are editing doesn't
// jump or vanish because of what you typed into it. The order is applied again once focus has really left the list.
import { useEffect, useMemo, useRef, useState, type RefObject } from "react";

/** Where a menu or select opened from a row is drawn: outside the list, but still part of editing it. */
const POPUP = "[role=listbox],[role=menu],[role=dialog],[data-radix-popper-content-wrapper]";

/**
 * @param listRef the list element that holds the rows
 * @param ids the field array's ids, by index
 * @param live the indexes to draw, in the order the controls give; every one is drawn
 * Returns `order` (the indexes to draw), the `onFocus` / `onBlur` for the list, and `clear` to end the hold.
 */
export function useHeldOrder(listRef: RefObject<HTMLElement | null>, ids: readonly string[], live: readonly number[]) {
  const [held, setHeld] = useState<string[] | null>(null);
  // Whether the last press was inside the list, for when focus is on the page itself. A press or focus that lands
  // outside the list (and outside any menu it opened) also ends the hold, for when no blur reached the list.
  const pointerInList = useRef(false);
  useEffect(() => {
    const inside = (target: EventTarget | null) => target instanceof Node && !!listRef.current?.contains(target);
    const outside = (target: EventTarget | null) =>
      target instanceof Element && !inside(target) && !target.contains(listRef.current) && !target.closest(POPUP);
    const press = (event: PointerEvent) => {
      pointerInList.current = inside(event.target);
      if (outside(event.target)) setHeld(null);
    };
    const focus = (event: FocusEvent) => {
      if (outside(event.target)) setHeld(null);
    };
    document.addEventListener("pointerdown", press, true);
    document.addEventListener("focusin", focus);
    return () => {
      document.removeEventListener("pointerdown", press, true);
      document.removeEventListener("focusin", focus);
    };
  }, [listRef]);

  const order = useMemo(() => {
    if (!held) return [...live];
    const byId = new Map(ids.map((id, i) => [id, i]));
    const kept = held.flatMap((id) => (byId.has(id) ? [byId.get(id)!] : []));
    return [...kept, ...live.filter((i) => !kept.includes(i))];
  }, [live, ids, held]);

  const onFocus = () => setHeld((current) => current ?? order.flatMap((i) => (ids[i] ? [ids[i]] : [])));
  // Focus has really left the list only when, a frame later, it is on something outside it. Not when it is nowhere
  // (a click on text in a row), nor inside a menu or select the list opened, which sits outside it in the page.
  const onBlur = () => {
    requestAnimationFrame(() => {
      const active = document.activeElement;
      if (listRef.current?.contains(active)) return;
      // Focus on the page itself, or on a container around the list (the form takes it on a click), is nowhere.
      if (active && active !== document.body && !active.contains(listRef.current)) {
        if (!active.closest(POPUP)) setHeld(null);
      } else if (!pointerInList.current) setHeld(null);
    });
  };

  return { order, onFocus, onBlur, clear: () => setHeld(null) };
}
