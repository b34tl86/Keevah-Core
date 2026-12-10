// The shape of whats-new.json, generated from CHANGELOG.md by scripts/build-whats-new.mjs (git-ignored).
// All text is plain: links, `code`, **bold** and issue references like (#12) are already removed.

export interface WhatsNewItem {
  /** The short bold lead of the bullet without its closing full stop, or null when there is none or it is a long sentence (then text holds it all). */
  title: string | null;
  text: string;
  /** Nested sub-bullets under this bullet, in order; deeper levels (3+) are flattened into this one list. Absent when there are none. */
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
