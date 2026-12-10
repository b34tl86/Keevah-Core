import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { parseChangelog } from "./build-whats-new.mjs";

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
