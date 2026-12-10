// The shape of whats-new.json, generated from CHANGELOG.md by scripts/build-whats-new.mjs (git-ignored).
// All text is plain: links, `code`, **bold** and issue references like (#12) are already removed.

export interface WhatsNewItem {
  /** The bold lead of the bullet without its closing full stop, or null when the bullet has none. */
  title: string | null;
  text: string;
  /** Nested sub-bullets under this bullet, in order. Absent when there are none. */
  details?: string[];
}

export interface WhatsNewGroup {
  /** The ### heading: "Added", "Changed", "Fixed", "Security", ... */
  label: string;
  items: WhatsNewItem[];
}

export interface Release {
  version: string;
  /** YYYY-MM-DD */
  date: string;
  /** The sentence(s) under the release heading. */
  summary: string;
  groups: WhatsNewGroup[];
}

declare const releases: Release[];
export default releases;
