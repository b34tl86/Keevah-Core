/**
 * Puts focus on `el` once a closing dialog has finished its own focus handling (a confirm has no trigger of its
 * own to return to, so the button that opened it is put back by hand).
 */
export function refocusSoon(el: HTMLElement | null | undefined) {
  setTimeout(() => {
    if (el?.isConnected) el.focus();
  }, 0);
}
