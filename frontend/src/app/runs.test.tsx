import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { PID_AT, PID_VL } from "../mocks/data";
import { currentPath, resetNavigation } from "../mocks/navigation";
import { readRun, resetRuns } from "../mocks/runs";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { IntakeScreen } from "./(app)/runs/new/IntakeScreen";
import { ProgressScreen } from "./(app)/runs/[rid]/progress/ProgressScreen";
import { ProjectOverview } from "./(app)/projects/[pid]/ProjectOverview";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));
vi.mock("../lib/polling", () => ({ POLL_INTERVAL_MS: 20 }));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  // Mock runs advance one phase per read and are shared module state; start each test clean.
  resetRuns();
  resetNavigation("/runs/new");
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

async function fillStep1(pid: string, mode: "public" | "mock" = "public") {
  const project = await screen.findByLabelText(L.run_intake.field_project);
  await screen.findByRole("option", { name: /Viking/ });
  fireEvent.change(project, { target: { value: pid } });
  fireEvent.change(screen.getByLabelText(L.run_intake.field_period_start), { target: { value: "2030-04-01" } });
  fireEvent.change(screen.getByLabelText(L.run_intake.field_period_end), { target: { value: "2030-06-30" } });
  fireEvent.change(screen.getByLabelText(L.run_intake.field_reference_date), { target: { value: "2030-06-30" } });
  if (mode === "mock") fireEvent.click(screen.getByLabelText(L.run_mode.mock));
}

async function toStep2(pid: string, mode: "public" | "mock" = "public") {
  await fillStep1(pid, mode);
  fireEvent.click(screen.getByRole("button", { name: L.run_intake.next }));
  await screen.findByRole("button", { name: L.run_intake.submit });
}

describe("intake two steps", () => {
  it("preselects the project from the URL and blocks next until the form is complete", async () => {
    resetNavigation(`/runs/new?project_id=${PID_VL}`);
    render(wrap(<IntakeScreen />));
    const select = (await screen.findByLabelText(L.run_intake.field_project)) as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe(PID_VL));
    expect((screen.getByRole("button", { name: L.run_intake.next }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(L.run_intake.field_period_start), { target: { value: "2030-07-01" } });
    fireEvent.change(screen.getByLabelText(L.run_intake.field_period_end), { target: { value: "2030-06-30" } });
    expect(screen.getByText(L.run_intake.invalid_period)).toBeTruthy();
  });

  it("shows the mock-defaults option only for the mock mode, with its scope explained", async () => {
    render(wrap(<IntakeScreen />));
    await screen.findByLabelText(L.run_intake.field_project);
    expect(screen.queryByLabelText(L.run_intake.mock_defaults)).toBeNull();
    fireEvent.click(screen.getByLabelText(L.run_mode.mock));
    expect(screen.getByLabelText(L.run_intake.mock_defaults)).toBeTruthy();
    expect(screen.getByText(L.run_intake.mock_defaults_help)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(L.run_mode.public));
    expect(screen.queryByLabelText(L.run_intake.mock_defaults)).toBeNull();
  });

  it("sends apply_mock_defaults only for a mock run", async () => {
    const bodies: { mode: string; apply_mock_defaults: boolean }[] = [];
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs\\:preview`, async ({ request }) => {
        bodies.push((await request.json()) as { mode: string; apply_mock_defaults: boolean });
        return HttpResponse.json({ inputs: [], exclusions: [], missing: [], version_conflicts: [], warnings: [] });
      }),
    );
    render(wrap(<IntakeScreen />));
    await fillStep1(PID_VL, "mock");
    fireEvent.click(screen.getByLabelText(L.run_intake.mock_defaults));
    fireEvent.click(screen.getByRole("button", { name: L.run_intake.next }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ mode: "mock", apply_mock_defaults: true });
  });

  it("step 2 lists selected versions with the mock badge and the excluded version with its reason", async () => {
    render(wrap(<IntakeScreen />));
    await toStep2(PID_VL, "mock");
    expect(screen.getByText("MOCK_조건서.pdf", { selector: "td" })).toBeTruthy();
    expect(screen.getAllByText(L.flag.mock).length).toBeGreaterThan(0);
    const ex = screen.getByRole("region", { name: L.run_intake.exclusions_title });
    expect(within(ex).getByText(new RegExp(L.exclusion_reason.superseded))).toBeTruthy();
    expect(screen.queryByRole("region", { name: L.run_intake.missing_title })).toBeNull();
  });

  it("shows missing inputs as a non-blocking note and the version conflict warning", async () => {
    render(wrap(<IntakeScreen />));
    await toStep2(PID_AT);
    const missing = screen.getByRole("region", { name: L.run_intake.missing_title });
    expect(within(missing).getByText(L.run_intake.missing_note)).toBeTruthy();
    expect(within(missing).getByText(L.document_role.actuals)).toBeTruthy();
    const conflict = screen.getByRole("alert", { name: L.run_intake.conflict_title });
    expect(within(conflict).getByText(/계약서/)).toBeTruthy();
    expect((screen.getByRole("button", { name: L.run_intake.submit }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("with no data at all shows screen 68: documents link and no submit", async () => {
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs\\:preview`, () =>
        HttpResponse.json({ inputs: [], exclusions: [], missing: ["contract", "model", "actuals"], version_conflicts: [], warnings: [] }),
      ),
    );
    render(wrap(<IntakeScreen />));
    await toStep2(PID_VL);
    expect(screen.getByText(L.run_intake.no_data_title)).toBeTruthy();
    expect(screen.getByRole("link", { name: L.run_intake.go_documents }).getAttribute("href")).toBe(`/projects/${PID_VL}/documents`);
    expect((screen.getByRole("button", { name: L.run_intake.submit }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("a 201 goes to the progress screen", async () => {
    render(wrap(<IntakeScreen />));
    await toStep2(PID_VL);
    fireEvent.click(screen.getByRole("button", { name: L.run_intake.submit }));
    await waitFor(() => expect(currentPath()).toMatch(/^\/runs\/90000000-0000-4000-8000-\d{12}\/progress$/));
  });

  it("a 200 existing run shows the notice with a link instead of navigating", async () => {
    const rid = "90000000-0000-4000-8000-0000000000ff";
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs`, async () => {
        return HttpResponse.json({ existing: true, run: { id: rid, run_no: "MOCK-RUN-EX" } }, { status: 200 });
      }),
    );
    render(wrap(<IntakeScreen />));
    await toStep2(PID_VL);
    fireEvent.click(screen.getByRole("button", { name: L.run_intake.submit }));
    const note = await screen.findByRole("status");
    expect(within(note).getByText(L.run_intake.existing_title)).toBeTruthy();
    expect(within(note).getByRole("link").getAttribute("href")).toBe(`/runs/${rid}/progress`);
  });

  it("disables submit with a reason when nobody is signed in as operator", async () => {
    clearSession();
    resetAuthForTests();
    render(wrap(<IntakeScreen />));
    await toStep2(PID_VL);
    expect((screen.getByRole("button", { name: L.run_intake.submit }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(L.run_intake.forbidden_reason)).toBeTruthy();
  });
});

describe("project overview link", () => {
  it("links the start-run action to the intake screen with the project", async () => {
    render(wrap(<ProjectOverview pid={PID_VL} />));
    const link = await screen.findByRole("link", { name: L.projects.start_run });
    expect(link.getAttribute("href")).toBe(`/runs/new?project_id=${PID_VL}`);
  });
});

describe("run progress", () => {
  async function createdRun(pid = PID_VL): Promise<string> {
    const res = await fetch(`${MOCK_API_BASE}/v1/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_id: pid, period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, reference_date: "2030-06-30", mode: "mock" }),
    });
    return ((await res.json()) as { run: { id: string } }).run.id;
  }

  it("groups nodes into three stages and shows the prep branches side by side", async () => {
    const rid = await createdRun();
    // Pin the first phase: the mock advances on every read and polling runs every 20 ms here,
    // so under a loaded test run a second poll could land before these assertions.
    const firstPhase = readRun(rid);
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () => HttpResponse.json(firstPhase)));
    render(wrap(<ProgressScreen rid={rid} />));
    for (const k of ["stage_1", "stage_2", "stage_3"] as const) await screen.findByRole("region", { name: L.run_progress[k] });
    const group = screen.getByRole("group", { name: L.run_progress.parallel_note });
    const nodes = Array.from(group.querySelectorAll("[data-node]")).map((n) => n.getAttribute("data-node"));
    expect(nodes).toEqual(["index_clauses", "map_model", "prep_actuals"]);
    // The first poll has all three branches running at once.
    expect(Array.from(group.querySelectorAll("[data-status]")).every((n) => n.getAttribute("data-status") === "running")).toBe(true);
    expect(screen.getByText(L.run_node.compare)).toBeTruthy();
    expect(screen.getAllByText(L.flag.mock).length).toBeGreaterThan(0);
  });

  it("polls until waiting_review, shows work/reuse and the next-action, then stops polling", async () => {
    const rid = await createdRun();
    let calls = 0;
    server.events.on("request:start", ({ request }) => {
      if (request.method === "GET" && request.url.endsWith(`/v1/runs/${rid}`)) calls += 1;
    });
    render(wrap(<ProgressScreen rid={rid} />));
    const stopped = await screen.findByRole("region", { name: L.run_progress.stopped_title }, { timeout: 3000 });
    expect(within(stopped).getByText(new RegExp(L.run_progress.next_review))).toBeTruthy();
    expect(screen.getByText("새로 3 · 재사용 8")).toBeTruthy();
    expect(screen.getByText(new RegExp(rid))).toBeTruthy();
    const seen = calls;
    await new Promise((r) => setTimeout(r, 150));
    expect(calls).toBe(seen);
    server.events.removeAllListeners();
  });

  it("shows the failure reason and stops polling when the run failed", async () => {
    let calls = 0;
    server.use(
      http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () => {
        calls += 1;
        return HttpResponse.json({
          id: "r1", run_no: "MOCK-RUN-F", project: { id: PID_VL, code: "MOCK-VL", name: "모의 Viking Link" }, mode: "mock", is_mock: true,
          period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, reference_date: "2030-06-30", status: "failed", counts: {},
          created_at: "2030-10-01T09:00:00Z", updated_at: "2030-10-01T09:00:00Z", apply_mock_defaults: false, steps: [], inputs: [], exclusions: [], missing: [],
          warnings: [{ code: "NODE_FAILED", message: "모의 실패 사유" }],
        });
      }),
    );
    render(wrap(<ProgressScreen rid="r1" />));
    const box = await screen.findByRole("alert", { name: L.run_progress.failed_title });
    expect(within(box).getByText("모의 실패 사유")).toBeTruthy();
    await new Promise((r) => setTimeout(r, 120));
    expect(calls).toBe(1);
  });

  it("links a supplement request to the documents screen", async () => {
    server.use(
      http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () =>
        HttpResponse.json({
          id: "r2", run_no: "MOCK-RUN-S", project: { id: PID_VL, code: "MOCK-VL", name: "모의 Viking Link" }, mode: "public", is_mock: false,
          period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, reference_date: "2030-06-30", status: "waiting_supplement", counts: {},
          created_at: "2030-10-01T09:00:00Z", updated_at: "2030-10-01T09:00:00Z", apply_mock_defaults: false, steps: [], inputs: [], exclusions: [], missing: [], warnings: [],
        }),
      ),
    );
    render(wrap(<ProgressScreen rid="r2" />));
    const link = await screen.findByRole("link", { name: L.run_progress.next_supplement });
    expect(link.getAttribute("href")).toBe(`/projects/${PID_VL}/documents`);
  });
});
