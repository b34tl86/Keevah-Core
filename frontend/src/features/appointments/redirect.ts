/** Sends the browser to Google's or Microsoft's sign-in page. Its own module, so tests can stand in for it. */
export function leaveFor(url: string): void {
  window.location.assign(url);
}
