// Builds src/features/guide/whats-new.json (the About Keevah page's "What's new") from ../CHANGELOG.md.
// Runs before `vitest` and `vite build` (see package.json). The JSON is git-ignored, so a fresh clone makes it here.
// No dependencies. The shape is described in src/features/guide/whats-new.d.ts.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const HEADING = /^## \[([^\]]+)\](?:\s+-\s+(\d{4}-\d{2}-\d{2}))?\s*$/;
const PRERELEASE = /^\d+\.\d+\.\d+-/;
const MARK = "\u0000"; // stands in for an internal identifier until its sentence is dropped
const ENTITIES = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'", "&nbsp;": " " };
const TITLE_MAX = 90; // a bold lead is a title only if it is short...
const TITLE_MAX_NO_STOP = 60; // ...and shorter still when it doesn't end in a full stop or colon

const looksInternal = (code) => /[._/{}]|\(\)/.test(code) || /^(GET|POST|PUT|PATCH|DELETE|HEAD)\s/.test(code);

// Markdown to the plain text the page shows: links keep their text (the URL may hold one level of parentheses),
// refs like (#12, #34) and (issue #5) go, and so do code spans that are identifiers or routes (members.change_role,
// DELETE /api/...). Such a span in parentheses leaves no trace; any other leaves a sentence that can't be read
// without it, so that sentence is dropped.
function plain(s) {
  let t = s
    .replace(/\s*\((?:issue\s+)?#\d+(?:\s*,\s*#?\d+)*\)/gi, "")
    .replace(/\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)/g, "$1")
    .replace(/`([^`]*)`/g, (_, code) => (looksInternal(code) ? MARK : code))
    .replace(new RegExp(`\\s*\\((?:${MARK}|[\\s,;]|and|or)+\\)`, "g"), "")
    .replace(/~~[^~]*~~/g, "")
    .replace(/<\/?[a-z][^>]*>/gi, "")
    .replace(/&(?:amp|lt|gt|quot|nbsp|#39);/g, (e) => ENTITIES[e] ?? e)
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*(?=$|[\s).,;:])/g, "$1$2")
    .replace(/\*\*|`/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (t.includes(MARK)) {
    t = t
      .split(/(?<=[.!?])\s+/)
      .filter((x) => !x.includes(MARK))
      .join(" ");
  }
  return t.replace(/\s+([,.;:])/g, "$1").trim();
}

function toItem(raw, details) {
  const lead = /^\*\*(.+?)\*\*\s*(.*)$/.exec(raw);
  let item = { title: null, text: plain(raw) };
  if (lead) {
    const stop = /[.:]\s*$/.test(lead[1]);
    const title = plain(lead[1]).replace(/[.:]$/, "");
    const text = plain(lead[2]).replace(/^[.,;:]\s*/, "");
    if (title && text && title.length <= (stop ? TITLE_MAX : TITLE_MAX_NO_STOP)) item = { title, text };
  }
  if (details.length) item.details = details.map(plain).filter(Boolean);
  return item;
}

/** Problems that should stop the build: no releases, or a release with neither summary nor items. */
export function problems(releases) {
  if (!releases.length) return ["CHANGELOG.md has no dated release section"];
  return releases
    .filter((r) => !r.summary && !r.groups.some((g) => g.items.length))
    .map((r) => `${r.version} has no summary and no items`);
}

/** Item text that still looks like an internal identifier or route: worth a look, never a failure. */
export function suspicious(releases) {
  const out = [];
  for (const r of releases)
    for (const g of r.groups)
      for (const i of g.items) {
        const text = [i.title ?? "", i.text, ...(i.details ?? [])].join(" ");
        if (/\b[a-z]+\.[a-z_]+\b|\/api\/|\b[a-z]+_[a-z_]+\b/.test(text)) out.push(`${r.version}: ${text}`);
      }
  return out;
}

/** @returns {import("../src/features/guide/whats-new").Release[]} the newest `limit` dated, released versions, in file order. */
export function parseChangelog(markdown, limit = 10) {
  const releases = [];
  const seen = new Set();
  let rel = null; // the release being read, or null (Unreleased, undated, pre-release, duplicate, or before the first)
  let group = null;
  let item = null; // { raw, details }
  let fenced = false;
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
    if (/^\s*(```|~~~)/.test(line)) {
      fenced = !fenced;
      continue;
    }
    if (fenced || /^\s*\|/.test(line)) continue; // code blocks and tables are not for this page
    const h = HEADING.exec(line);
    if (h) {
      closeRelease();
      if (h[2] && !PRERELEASE.test(h[1]) && !seen.has(h[1])) {
        seen.add(h[1]);
        rel = { version: h[1], date: h[2], summary: "", groups: [] };
      }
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
      // any depth of nesting is flattened into the parent's details, in order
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
  const bad = problems(out);
  if (bad.length) throw new Error(bad.join("; "));
  for (const w of suspicious(out)) console.warn(`WARNING whats-new text looks internal: ${w}`);
  writeFileSync(new URL("../src/features/guide/whats-new.json", import.meta.url), `${JSON.stringify(out, null, 2)}\n`);
  console.log(`whats-new.json: ${out.length} releases, newest ${out[0].version}`);
}
