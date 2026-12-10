// Builds src/features/guide/whats-new.json (the About Keevah page's "What's new") from ../CHANGELOG.md.
// Runs before `vitest` and `vite build` (see package.json). The JSON is git-ignored, so a fresh clone makes it here.
// No dependencies. The shape is described in src/features/guide/whats-new.d.ts.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const HEADING = /^## \[([^\]]+)\](?:\s+-\s+(\d{4}-\d{2}-\d{2}))?\s*$/;

// Markdown to the plain text the page shows: links keep their text, refs like (#12, #34) and (issue #5) go.
function plain(s) {
  return s
    .replace(/\s*\((?:issue\s+)?#\d+(?:\s*,\s*#?\d+)*\)/gi, "")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*(?=$|[\s).,;:])/g, "$1$2")
    .replace(/\s+/g, " ")
    .trim();
}

function toItem(raw, details) {
  const lead = /^\*\*(.+?)\*\*\s*(.*)$/.exec(raw);
  const item = lead
    ? { title: plain(lead[1]).replace(/[.:]$/, ""), text: plain(lead[2]).replace(/^[.,;:]\s*/, "") }
    : { title: null, text: plain(raw) };
  if (details.length) item.details = details.map(plain).filter(Boolean);
  return item;
}

/** @returns {import("../src/features/guide/whats-new").Release[]} the newest `limit` dated releases, in file order. */
export function parseChangelog(markdown, limit = 10) {
  const releases = [];
  let rel = null; // the dated release being read, or null (Unreleased, undated, or before the first)
  let group = null;
  let item = null; // { raw, details }
  const summary = [];

  const closeItem = () => {
    if (item && group) group.items.push(toItem(item.raw, item.details));
    item = null;
  };
  const closeRelease = () => {
    closeItem();
    if (rel) {
      rel.summary = plain(summary.join(" "));
      rel.groups = rel.groups.filter((g) => g.items.length);
      releases.push(rel);
    }
    rel = null;
    group = null;
    summary.length = 0;
  };

  for (const line of markdown.split(/\r?\n/)) {
    const h = HEADING.exec(line);
    if (h) {
      closeRelease();
      if (h[2]) rel = { version: h[1], date: h[2], summary: "", groups: [] };
      continue;
    }
    if (!rel) continue;
    const g = /^### (.+?)\s*$/.exec(line);
    if (g) {
      closeItem();
      group = { label: g[1], items: [] };
      rel.groups.push(group);
    } else if (!group) {
      if (line.trim()) summary.push(line.trim());
    } else if (/^[-*] /.test(line)) {
      closeItem();
      item = { raw: line.slice(2).trim(), details: [] };
    } else if (item && /^\s+[-*] /.test(line)) {
      item.details.push(line.replace(/^\s+[-*] /, "").trim());
    } else if (item && /^\s+\S/.test(line)) {
      // a wrapped continuation line
      if (item.details.length) item.details[item.details.length - 1] += ` ${line.trim()}`;
      else item.raw += ` ${line.trim()}`;
    }
  }
  closeRelease();
  return releases.slice(0, limit);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const md = readFileSync(new URL("../../CHANGELOG.md", import.meta.url), "utf8");
  const out = parseChangelog(md);
  if (!out.length) throw new Error("CHANGELOG.md has no dated release section");
  writeFileSync(new URL("../src/features/guide/whats-new.json", import.meta.url), `${JSON.stringify(out, null, 2)}\n`);
  console.log(`whats-new.json: ${out.length} releases, newest ${out[0].version}`);
}
