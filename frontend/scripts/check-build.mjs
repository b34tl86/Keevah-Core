// Runs after `vite build`. Fails the build when:
//   - the JS needed for first load is over 202 KB gzip, or a lazy route chunk is over 80 KB gzip;
//   - dist/index.html contains an inline <script> or style="" (the CSP allows only same-origin files);
//   - a stylesheet the page links declares a bundled font other than Fira Sans (src/theme/fonts.ts links those
//     only for an organisation that uses one);
//   - the page's stylesheets or a font sheet hold a url(data:...), or a ?url sheet was inlined into the JS as
//     data:text/css: the CSP's font-src 'self' refuses fonts as data: URLs, so fonts must stay files.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const DIST = fileURLToPath(new URL("../dist/", import.meta.url));
// 202 since department rings (a choice on every department row); 201 since the Reception page: the nav item, its route, the alerts mount and the two new Call timing settings (which
// the settings search lists) add about half a kilobyte to the first load; the page itself is a lazy chunk.
const BUDGET_INITIAL_KB = 202;
const BUDGET_LAZY_KB = 80;

const html = readFileSync(join(DIST, "index.html"), "utf8");
const problems = [];

for (const [tag] of html.matchAll(/<script\b[^>]*>/g)) {
  if (!/\bsrc=/.test(tag)) problems.push(`inline <script> in index.html: ${tag}`);
}
if (/\sstyle=/.test(html)) problems.push("inline style attribute in index.html");

const kb = (file) => gzipSync(readFileSync(join(DIST, file))).length / 1024;
const referenced = new Set([...html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.(?:js|css))"/g)].map((m) => m[1]));
const assets = readdirSync(join(DIST, "assets"))
  .map((name) => `assets/${name}`)
  .filter((file) => statSync(join(DIST, file)).isFile());

const initialJs = [...referenced].filter((f) => f.endsWith(".js"));
const read = (file) => readFileSync(join(DIST, file), "utf8");
const pageCss = [...referenced].filter((f) => f.endsWith(".css"));
const fontSheets = assets.filter((f) => f.endsWith(".css") && read(f).includes("@font-face"));
for (const f of pageCss) {
  const font = /font-family:\s*["']?(Inter|IBM Plex Sans|Noto Sans)/.exec(read(f));
  if (font) problems.push(`${f} declares ${font[1]}, which should load only for an organisation that uses it`);
}
for (const f of new Set([...pageCss, ...fontSheets])) {
  if (/url\(\s*["']?data:/i.test(read(f))) problems.push(`${f} has a url(data:...): fonts must be files (font-src 'self')`);
}
for (const f of assets.filter((f) => f.endsWith(".js"))) {
  if (/data:text\/css/i.test(read(f))) problems.push(`${f} inlines a stylesheet as data:text/css: font sheets must be files`);
}
const initialKb = initialJs.reduce((sum, f) => sum + kb(f), 0);
const css = assets.filter((f) => f.endsWith(".css"));
const lazy = assets.filter((f) => f.endsWith(".js") && !referenced.has(f));

const rows = [
  ...initialJs.map((f) => ["initial", f, kb(f)]),
  ...lazy.map((f) => ["lazy", f, kb(f)]),
  ...css.map((f) => ["css", f, kb(f)]),
].sort((a, b) => a[0].localeCompare(b[0]) || b[2] - a[2]);

console.log("\nBundle (gzip):");
for (const [kind, file, size] of rows) console.log(`  ${kind.padEnd(8)} ${size.toFixed(1).padStart(7)} KB  ${file}`);
console.log(`  initial JS total: ${initialKb.toFixed(1)} KB (budget ${BUDGET_INITIAL_KB} KB)\n`);

if (initialKb > BUDGET_INITIAL_KB) problems.push(`initial JS is ${initialKb.toFixed(1)} KB gzip, over the ${BUDGET_INITIAL_KB} KB budget`);
for (const f of lazy) {
  const size = kb(f);
  if (size > BUDGET_LAZY_KB) problems.push(`${f} is ${size.toFixed(1)} KB gzip, over the ${BUDGET_LAZY_KB} KB per-route budget`);
}

if (problems.length) {
  console.error("Build check failed:\n  - " + problems.join("\n  - "));
  process.exit(1);
}
console.log("Build check passed: no inline scripts, bundle within budget, bundled fonts only on demand and never as data: URLs.");
