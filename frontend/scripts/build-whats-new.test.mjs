import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { parseChangelog, problems, suspicious } from "./build-whats-new.mjs";

const FIXTURE = `# Changelog

## [Unreleased]

### Added
- Not released yet.

## [2.0.0] - 2026-12-01

Big things happen, and a second sentence follows.

### Added
- **Bold lead.** The rest of it, with [a link](https://example.com/x) and \`code\` and **bold** (#123).
- No bold lead here (#12, #34) and (issue #5) too.
- **Nested.** Parent text.
  - First detail (#7).
  - Second detail with [link](http://a.b).

### Fixed
- **Plain.** One.

## [1.9.0]

Undated, so skipped.

### Added
- **Skipped.** Nope.

## [1.8.0] - 2026-11-01

Older.

### Changed
- **Older.** Yes.
`;

const many = (n) =>
  Array.from({ length: n }, (_, i) => `## [1.${n - i}.0] - 2026-01-01\n\nSummary ${i}.\n\n### Added\n- **A.** b\n`).join("\n");

describe("parseChangelog", () => {
  const releases = parseChangelog(FIXTURE);

  it("drops Unreleased and releases without a date", () => {
    expect(releases.map((r) => r.version)).toEqual(["2.0.0", "1.8.0"]);
  });

  it("uses the sentence under the heading as the summary", () => {
    expect(releases[0]?.date).toBe("2026-12-01");
    expect(releases[0]?.summary).toBe("Big things happen, and a second sentence follows.");
  });

  it("groups by heading and splits a bold lead into the title", () => {
    const [added, fixed] = releases[0]?.groups ?? [];
    expect(added?.label).toBe("Added");
    expect(fixed?.label).toBe("Fixed");
    expect(added?.items[0]?.title).toBe("Bold lead");
    expect(fixed?.items[0]).toEqual({ title: "Plain", text: "One." });
  });

  it("reduces links, code and bold to plain text and strips refs", () => {
    expect(releases[0]?.groups[0]?.items[0]?.text).toBe("The rest of it, with a link and code and bold.");
  });

  it("gives title null and strips all three reference forms", () => {
    const item = releases[0]?.groups[0]?.items[1];
    expect(item?.title).toBeNull();
    expect(item?.text).toBe("No bold lead here and too.");
  });

  it("keeps nested bullets as details on the parent item", () => {
    const item = releases[0]?.groups[0]?.items[2];
    expect(item).toEqual({
      title: "Nested",
      text: "Parent text.",
      details: ["First detail.", "Second detail with link."],
    });
  });

  it("handles CRLF input", () => {
    expect(parseChangelog(FIXTURE.replace(/\n/g, "\r\n"))).toEqual(releases);
  });

  it("keeps the newest ten, in file order", () => {
    const out = parseChangelog(many(14));
    expect(out).toHaveLength(10);
    expect(out[0]?.version).toBe("1.14.0");
    expect(parseChangelog(many(14), 3)).toHaveLength(3);
  });
});

describe("the real CHANGELOG.md", () => {
  const real = parseChangelog(readFileSync(resolve(process.cwd(), "..", "CHANGELOG.md"), "utf8"));

  it("yields releases that each have a date, a summary and an item", () => {
    expect(real.length).toBeGreaterThan(0);
    expect(real.length).toBeLessThanOrEqual(10);
    for (const r of real) {
      expect(r.date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      expect(r.summary.length).toBeGreaterThan(0);
      expect(r.groups.flatMap((g) => g.items).length).toBeGreaterThan(0);
      for (const it of r.groups.flatMap((g) => g.items)) {
        expect(it.text + (it.title ?? "")).not.toMatch(/\(#\d|\*\*|\]\(|`/);
      }
    }
  });
});

const one = (bullet, extra = "") =>
  parseChangelog(`## [1.0.0] - 2026-01-01\n\nS.\n\n### Added\n${bullet}\n${extra}`)[0]?.groups[0]?.items[0];

describe("plain text rules", () => {
  it("drops identifiers and routes, with the parentheses and words that only introduced them", () => {
    expect(one("- **Perm.** A new permission, **Handle requests** (`callers.data_requests`), for Owners.")?.text).toBe(
      "A new permission, Handle requests, for Owners.",
    );
    expect(one("- **Del.** Delete from Accounts (`DELETE /api/users/{user_id}/permanent`), with a prompt.")?.text).toBe(
      "Delete from Accounts, with a prompt.",
    );
    expect(one("- **Aud.** The `tenant.history_cleared` line counts them. It also counts downloads.")?.text).toBe(
      "It also counts downloads.",
    );
    expect(one("- **X.** Audited (`user.deleted`).")?.text).toBe("Audited.");
  });

  it("keeps code spans that are plain words or labels", () => {
    expect(one("- **X.** Set `Owner` or `write` here.")?.text).toBe("Set Owner or write here.");
  });

  it("handles a link whose URL has parentheses", () => {
    expect(one("- No lead: [docs](https://en.wikipedia.org/wiki/Foo_(bar)) and `code` (#12, #34).")?.text).toBe(
      "No lead: docs and code.",
    );
  });

  it("skips fenced code and table lines, and joins paragraphs with a space", () => {
    const item = one("- **Fenced.** Before.", "```\nnpm run x\n```\n| a | b |\n|---|---|\n| 1 | 2 |\n  more words.");
    expect(item?.text).toBe("Before. more words.");
  });

  it("flattens deeper nesting into details, in order", () => {
    expect(one("- **N.** P.", "  - one\n    - two\n      - three")?.details).toEqual(["one", "two", "three"]);
  });

  it("makes a long or whole-sentence bold lead no title and strips the asterisks", () => {
    const long = "**Repeat callers in the Department summary now count every form of a number as one caller** (+971…), for each organisation.";
    expect(one(`- ${long}`)).toEqual({
      title: null,
      text: "Repeat callers in the Department summary now count every form of a number as one caller (+971…), for each organisation.",
    });
    expect(one("- **Everything is bold.**")).toEqual({ title: null, text: "Everything is bold." });
  });

  it("keeps the first of duplicate versions and skips pre-releases", () => {
    const md = `## [2.0.0-rc.1] - 2026-02-01\n\nRc.\n\n### Added\n- **A.** b\n\n## [1.0.0] - 2026-01-02\n\nFirst.\n\n### Added\n- **A.** b\n\n## [1.0.0] - 2026-01-01\n\nSecond.\n\n### Added\n- **A.** b\n`;
    const out = parseChangelog(md);
    expect(out.map((r) => [r.version, r.summary])).toEqual([["1.0.0", "First."]]);
  });

  it("strips strikethrough, entities, html tags and unclosed bold", () => {
    expect(one("- **T.** a ~~gone~~ b &amp; c &lt;d&gt; <b>e</b> **f")?.text).toBe("a b & c <d> e f");
  });
});

describe("guards", () => {
  it("reports no releases, or a release with no summary and no items", () => {
    expect(problems([])).toHaveLength(1);
    expect(problems([{ version: "1.0.0", date: "2026-01-01", summary: "", groups: [] }])).toHaveLength(1);
    expect(problems([{ version: "1.0.0", date: "2026-01-01", summary: "x", groups: [] }])).toEqual([]);
  });

  it("flags text that still looks internal", () => {
    const r = { version: "1", date: "d", summary: "s", groups: [{ label: "Added", items: [{ title: null, text: "see a.b_c" }] }] };
    expect(suspicious([r])).toHaveLength(1);
  });

  it("leaves nothing internal-looking in the real changelog's latest ten", () => {
    const real = parseChangelog(readFileSync(resolve(process.cwd(), "..", "CHANGELOG.md"), "utf8"));
    expect(suspicious(real)).toEqual([]);
    expect(problems(real)).toEqual([]);
  });

  it("gives the real 1.20.0 Changed bullets no title", () => {
    const real = parseChangelog(readFileSync(resolve(process.cwd(), "..", "CHANGELOG.md"), "utf8"), 50);
    const changed = real.find((r) => r.version === "1.20.0")?.groups.find((g) => g.label === "Changed");
    expect(changed?.items.length).toBeGreaterThan(0);
    for (const i of changed?.items ?? []) expect(i.title).toBeNull();
  });
});

describe("wiring", () => {
  // whats-new.json is git-ignored: every way of starting the dashboard from a fresh clone has to make it first.
  it("makes whats-new.json before dev, build, tests and the type check", () => {
    const { scripts } = JSON.parse(readFileSync(resolve(process.cwd(), "package.json"), "utf8"));
    for (const hook of ["predev", "prebuild", "pretest", "pretypecheck"]) expect(scripts[hook], hook).toBe("node scripts/build-whats-new.mjs");
  });
});
