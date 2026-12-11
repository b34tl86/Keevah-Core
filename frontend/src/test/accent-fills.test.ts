// An organisation's Accent colour (#22) is kept readable under --accent-foreground only. So wherever something is
// filled with the accent (bg-accent, under any variant: hover:, focus:, data-open: …), the same class list must set
// the text to text-accent-foreground under the same variant; muted text or an input border on an organisation's
// accent can fall to 1.7:1. Lists that only want a quiet hover use bg-muted instead.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = resolve(__dirname, "..");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

describe("accent fills", () => {
  it("set the accent's own text colour wherever they're used", () => {
    const missing: string[] = [];
    for (const file of sources(SRC)) {
      const text = readFileSync(file, "utf8");
      // Each string literal holding class names.
      for (const [literal] of text.matchAll(/"[^"\n]*"|`[^`]*`|'[^'\n]*'/g)) {
        for (const m of literal.matchAll(/(?<=^|[\s"'`])((?:[\w\-[\]&*=:/.]+:)?)bg-accent(?![\w-])/g)) {
          const variant = m[1]!;
          if (!literal.includes(`${variant}text-accent-foreground`)) missing.push(`${relative(SRC, file)}: ${variant}bg-accent`);
        }
      }
    }
    expect(missing).toEqual([]);
  });
});
