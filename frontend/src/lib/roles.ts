// Mirrors backend/dependencies.py role groups. The API enforces these; the UI only hides what
// the user can't use.
import type { Role } from "@/types/api";

export const ALL_ROLES: readonly Role[] = ["super_admin", "admin", "viewer"];
export const ADMIN_ROLES: readonly Role[] = ["super_admin", "admin"];
export const SUPER_ADMIN_ONLY: readonly Role[] = ["super_admin"];

export const isAdmin = (role: Role | undefined) => role === "admin" || role === "super_admin";
export const isSuper = (role: Role | undefined) => role === "super_admin";
