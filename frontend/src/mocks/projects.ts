import type { components } from "@covlens/contracts";
import { PROJECTS, projectDetail } from "./data";

type ProjectDetail = components["schemas"]["ProjectDetail"];
type ProjectCreate = components["schemas"]["ProjectCreate"];
type ProjectUpdate = components["schemas"]["ProjectUpdate"];

// Assets created or edited in the mock deployment; the seeded PROJECTS stay untouched.
const created: ProjectDetail[] = [];
const patches = new Map<string, ProjectUpdate>();
let seq = 0;

export function resetProjects(): void {
  created.length = 0;
  patches.clear();
  seq = 0;
}

export function allProjects(): ProjectDetail[] {
  return [...PROJECTS.map((p) => projectDetail(p)), ...created].map((p) => ({ ...p, ...(patches.get(p.id) ?? {}) }) as ProjectDetail);
}

export function findProject(pid: string): ProjectDetail | undefined {
  return allProjects().find((p) => p.id === pid);
}

export function createProject(body: ProjectCreate): ProjectDetail | "conflict" {
  if (allProjects().some((p) => p.code === body.code)) return "conflict";
  seq += 1;
  const p: ProjectDetail = {
    ...body,
    id: `10000000-0000-4000-8000-0000000b${String(seq).padStart(4, "0")}`,
    latest_run: null,
    readiness: "pending",
    review_pending: 0,
    archived: false,
    document_count: 0,
    documents_ready: 0,
    rules_summary: { extracted: false, rules_approved: 0, rules_total: 0, mappings_approved: 0, mappings_total: 0 },
    actuals_count: 0,
    run_count: 0,
  };
  created.push(p);
  return p;
}

export function updateProject(pid: string, body: ProjectUpdate): ProjectDetail | undefined {
  if (!findProject(pid)) return undefined;
  const clean = Object.fromEntries(Object.entries(body).filter(([, v]) => v !== undefined && v !== null)) as ProjectUpdate;
  patches.set(pid, { ...(patches.get(pid) ?? {}), ...clean });
  return findProject(pid);
}
