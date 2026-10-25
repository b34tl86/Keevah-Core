/** Puts focus on `el` once a closing dialog has finished its own focus handling. */
export function refocusSoon(el: HTMLElement | null | undefined) {
  setTimeout(() => {
    if (el?.isConnected) el.focus();
  }, 0);
}
