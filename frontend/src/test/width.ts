const original = { width: window.innerWidth, matchMedia: window.matchMedia };

/** Make the page `width` px wide: sets `innerWidth` and a `matchMedia` that answers `useIsMobile`'s query. */
export function setWidth(width: number): void {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: width });
  window.matchMedia = ((query: string) =>
    ({
      matches: width < 768 && query === "(max-width: 767px)",
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    }) as unknown as MediaQueryList) as typeof window.matchMedia;
}

/** Put the width and `matchMedia` back as the test environment had them. */
export function resetWidth(): void {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: original.width });
  window.matchMedia = original.matchMedia;
}
