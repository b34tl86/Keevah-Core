import * as lucide from "lucide-react";
import { describe, expect, it } from "vitest";
import roleCaps from "@/lib/role-caps.json";
import { routes } from "@/router";
import { capsFor } from "@/test/caps";
import type { Me } from "@/types/api";
import type { RouteObject } from "react-router";
import { FEATURES, STEPS, visible } from "./content";

const known = new Set(Object.values(roleCaps).flat());
const all = [...STEPS, ...FEATURES];

function me(caps: string[]): Me {
  return { is_super_admin: false, active: { capabilities: caps, appointments_enabled: true } } as unknown as Me;
}

/** Every full path the router answers, joining each route's path onto its parents (pathless layouts add nothing). */
function pathsOf(list: RouteObject[], prefix = ""): string[] {
  return list.flatMap((r) => {
    if (r.path === "*") return [];
    const here = r.path === undefined ? prefix : `${prefix}/${r.path}`.replace(/\/+/g, "/");
    return [here || "/", ...pathsOf(r.children ?? [], here)];
  });
}
const pascal = (n: string) => n.replace(/(^|-)(\w)/g, (_, __, c: string) => c.toUpperCase());
const ids = (role: "owner" | "admin" | "manager" | "staff" | "receptionist") =>
  visible(FEATURES, me(capsFor(role))).map((f) => f.id);

describe("the guide's steps and cards", () => {
  it("has four steps and nine cards", () => {
    expect(STEPS).toHaveLength(4);
    expect(FEATURES).toHaveLength(9);
  });

  it("links only to paths the router really has", () => {
    const paths = new Set(pathsOf(routes));
    for (const item of all) expect(paths.has(item.to), `${item.id} ${item.to}`).toBe(true);
    expect(paths.has("/settings/messages")).toBe(false);
    expect(paths.has("/foo/call-logs")).toBe(false);
  });

  it("asks only for capabilities that exist", () => {
    for (const item of all) {
      const caps = item.cap === undefined ? [] : [item.cap].flat();
      for (const cap of caps) expect(known.has(cap), `${item.id} ${cap}`).toBe(true);
    }
  });

  it("opens the staff directory as its page does: the step with settings.staff, the card with it or settings.sharing", () => {
    const staff = all.filter((i) => i.to === "/settings/staff");
    expect(staff.map((i) => [i.id, i.cap])).toEqual([
      ["step-staff", "settings.staff"],
      ["staff-directory", ["settings.staff", "settings.sharing"]],
    ]);
    // Someone given only "Manage who calls can be emailed to" sees the card, not the step.
    const sharing = me(["settings.sharing"]);
    expect(visible(STEPS, sharing).map((i) => i.id)).not.toContain("step-staff");
    expect(visible(FEATURES, sharing).map((i) => i.id)).toEqual(["staff-directory"]);
  });

  it("names the dashboard, not Overview, on the live calls card: super admins get the Group dashboard there", () => {
    const live = FEATURES.find((f) => f.id === "live-calls")!;
    expect([live.to, live.linkLabel]).toEqual(["/", "Open the dashboard"]);
  });

  it("uses real icons", () => {
    for (const f of FEATURES) expect((lucide as Record<string, unknown>)[pascal(f.icon)], f.icon).toBeTruthy();
  });

  it("drops what the person may not open and keeps what has no capability", () => {
    const items = [{ id: "a", cap: "reports.view" }, { id: "b" }, { id: "c", cap: ["knowledge.view", "knowledge.edit"] }] as never[];
    const list = (m: Me) => visible(items, m).map((i: { id: string }) => i.id);
    expect(list(me([]))).toEqual(["b"]);
    expect(list(me(["knowledge.edit"]))).toEqual(["b", "c"]);
    expect(list(me(["reports.view"]))).toEqual(["a", "b"]);
  });

  it("shows each built-in role the cards it can open", () => {
    expect(ids("owner")).toHaveLength(9);
    expect(ids("manager")).toEqual(["live-calls", "call-logs", "messages", "knowledge", "staff-directory", "reports"]);
    expect(ids("staff")).toEqual(["live-calls", "call-logs", "messages"]);
    expect(ids("receptionist")).toEqual(["live-calls", "call-logs", "messages", "appointments"]);
  });
});
