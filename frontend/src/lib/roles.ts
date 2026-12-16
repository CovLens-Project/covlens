import type { Role } from "@covlens/contracts";

// 05 §1: a reviewer holds every operator permission, so the hierarchy lives here once.
const RANK: Record<Role, number> = { operator: 1, reviewer: 2 };

export function hasRole(actual: Role | undefined, required: Role): boolean {
  return actual !== undefined && RANK[actual] >= RANK[required];
}
