import { describe, expect, it } from "vitest";
import vectors from "@/lib/look-vectors.json";
import type { Branding } from "@/types/api";
import { lookCss, lookFrom } from "./branding";

// The server's port (backend/services/org_look.py) must give these exact bytes.
const cases = vectors as unknown as { branding: Branding; css: string }[];

describe("look vectors shared with the server", () => {
  it.each(cases.map((v, i) => [i, v] as const))("case %i", (_i, v) => {
    const look = lookFrom(v.branding);
    expect(look ? lookCss(look) : "").toBe(v.css);
  });
});
