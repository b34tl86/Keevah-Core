import { describe, expect, it } from "vitest";
import pagesSource from "@/features/settings/pages.ts?raw";
import roleCaps from "@/lib/role-caps.json";
import routerSource from "@/router.tsx?raw";
import { capsFor } from "@/test/caps";
import { FEATURES, STEPS, visible } from "./content";
import type { Me } from "@/types/api";

const known = new Set(Object.values(roleCaps).flat());
const all = [...STEPS, ...FEATURES];

function me(caps: string[]): Me {
  return { is_super_admin: false, active: { capabilities: caps, appointments_enabled: true } } as unknown as Me;
}

describe("the guide's steps and cards", () => {
  it("has four steps and nine cards", () => {
    expect(STEPS).toHaveLength(4);
    expect(FEATURES).toHaveLength(9);
  });

  it("links only to pages the router has", () => {
    for (const item of all) {
      const parts = item.to.split("/").filter(Boolean);
      if (parts.length === 0) continue;
      const last = parts[parts.length - 1]!;
      const inRouter = routerSource.includes(`path: "${last}"`);
      const inSettings = parts[0] === "settings" && pagesSource.includes(`path: "${item.to}"`);
      expect(inRouter || inSettings, item.id + " " + item.to).toBe(true);
    }
  });

  it("asks only for capabilities that exist", () => {
    for (const item of all) {
      const caps = item.cap === undefined ? [] : [item.cap].flat();
      for (const cap of caps) expect(known.has(cap), `${item.id} ${cap}`).toBe(true);
    }
  });

  it("drops what the person may not open and keeps what has no capability", () => {
    const items = [
      { id: "a", cap: "reports.view" },
      { id: "b" },
      { id: "c", cap: ["knowledge.view", "knowledge.edit"] },
    ] as never[];
    expect(visible(items, me([])).map((i: { id: string }) => i.id)).toEqual(["b"]);
    expect(visible(items, me(["knowledge.edit"])).map((i: { id: string }) => i.id)).toEqual(["b", "c"]);
    expect(visible(items, me(["reports.view"])).map((i: { id: string }) => i.id)).toEqual(["a", "b"]);
  });

  it("a receptionist loses the cards they cannot open; an owner sees all", () => {
    const owner = me(capsFor("owner"));
    expect(visible(FEATURES, owner)).toHaveLength(9);
    expect(visible(FEATURES, me([])).length).toBeLessThan(9);
  });
});
