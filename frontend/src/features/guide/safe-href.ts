// The links the guide draws (#62), checked as the server's safe_href checks them (backend/services/guide_blocks.py),
// in the reading view and in Ask for help's answers. Whatever the server sent, anything else is shown as words.

/** A page of the dashboard: one slash, then no slash or backslash, and no space, tab, line break, quote or bracket
 * anywhere (a browser would read "/\t/x" as //x, another site). */
export const LOCAL_HREF = /^\/(?![/\\])[^\s<>"'`\\]*$/;
/** An https address, for the manuals' own links out. */
export const WEB_HREF = /^https:\/\/[A-Za-z0-9.-]+(?::\d{1,5})?(?:[/?#][^\s<>"'`\\]*)?$/;

export const isPage = (href: string) => LOCAL_HREF.test(href);
export const isWebAddress = (href: string) => WEB_HREF.test(href);
