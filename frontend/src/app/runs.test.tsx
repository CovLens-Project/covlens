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

async function fillStep1(pid: string) {
  const project = await screen.findByLabelText(L.run_intake.field_project);
  await screen.findByRole("option", { name: /Viking/ });
  fireEvent.change(project, { target: { value: pid } });
  // The project has due periods, so its dates sit behind "날짜 수정" (prototype).
  fireEvent.click(await screen.findByRole("button", { name: L.run_intake.edit_dates }));
  fireEvent.change(screen.getByLabelText(L.run_intake.field_period_start), { target: { value: "2030-04-01" } });
  fireEvent.change(screen.getByLabelText(L.run_intake.field_period_end), { target: { value: "2030-06-30" } });
  fireEvent.change(screen.getByLabelText(L.run_intake.field_reference_date), { target: { value: "2030-06-30" } });
}

async function toStep2(pid: string) {
  await fillStep1(pid);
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
    fireEvent.click(await screen.findByRole("button", { name: L.run_intake.edit_dates }));
    fireEvent.change(screen.getByLabelText(L.run_intake.field_period_start), { target: { value: "2030-07-01" } });
    fireEvent.change(screen.getByLabelText(L.run_intake.field_period_end), { target: { value: "2030-06-30" } });
    expect(screen.getByText(L.run_intake.invalid_period)).toBeTruthy();
  });

  it("picks a due period for the project, fills the dates from it and notes that no check covers it yet", async () => {
    resetNavigation(`/runs/new?project_id=${PID_VL}`);
    render(wrap(<IntakeScreen />));
    const period = (await screen.findByLabelText(L.run_intake.field_period)) as HTMLSelectElement;
    await waitFor(() => expect(period.options.length).toBeGreaterThan(1));
    expect(screen.queryByLabelText(L.run_intake.field_period_start)).toBeNull();
    fireEvent.change(period, { target: { value: period.options[1]?.value ?? "" } });
    expect(await screen.findByText(`✓ ${L.run_intake.no_same}`)).toBeTruthy();
    expect((screen.getByRole("button", { name: L.run_intake.next }) as HTMLButtonElement).disabled).toBe(false);
  });

  // One intake flow (D-32): no run-mode choice or mock-defaults option on screen or in the request.
  it("offers no run-mode choice and sends no run mode or mock-defaults field", async () => {
    const bodies: Record<string, unknown>[] = [];
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs\\:preview`, async ({ request }) => {
        bodies.push((await request.json()) as Record<string, unknown>);
        return HttpResponse.json({ inputs: [], exclusions: [], missing: [], version_conflicts: [], warnings: [] });
      }),
    );
    render(wrap(<IntakeScreen />));
    await fillStep1(PID_VL);
    fireEvent.click(screen.getByRole("button", { name: L.run_intake.next }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).not.toHaveProperty("mode");
    expect(bodies[0]).not.toHaveProperty("apply_mock_defaults");
  });

  it("step 2 lists selected versions without a mock badge and the excluded version with its reason", async () => {
    render(wrap(<IntakeScreen />));
    await toStep2(PID_VL);
    expect(screen.getByText("VL_조건서.pdf", { selector: "span" })).toBeTruthy();
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
    const ex = screen.getByRole("region", { name: L.run_intake.exclusions_title });
    expect(within(ex).getByText(new RegExp(L.exclusion_reason.superseded))).toBeTruthy();
    expect(screen.queryByRole("region", { name: L.run_intake.missing_title })).toBeNull();
  });

  it("shows missing inputs as a non-blocking note and the version conflict warning", async () => {
    render(wrap(<IntakeScreen />));
    await toStep2(PID_AT);
    const missing = screen.getByRole("region", { name: L.run_intake.missing_title });
    expect(within(missing).getByText(L.run_intake.missing_note)).toBeTruthy();
    // The missing role is its own amber row in the input list, not a bullet of the note.
    const row = document.querySelector('[data-missing="actuals"]') as HTMLElement;
    expect(within(row).getByText(L.document_role.actuals)).toBeTruthy();
    expect(within(row).getByText(L.run_intake.missing_row)).toBeTruthy();
    const conflict = screen.getByRole("alert", { name: L.run_intake.conflict_title });
    expect(within(conflict).getByText(/계약서/)).toBeTruthy();
    expect((screen.getByRole("button", { name: L.run_intake.submit }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("adds the rule and mapping approval rows, the market row and the reference documents to the checklist", async () => {
    render(wrap(<IntakeScreen />));
    await toStep2(PID_VL);
    const rules = (await waitFor(() => {
      const el = document.querySelector('[data-extra="rules"]');
      if (!el) throw new Error("rules row missing");
      return el;
    })) as HTMLElement;
    expect(within(rules).getByText("승인 4 / 6")).toBeTruthy();
    expect(within(rules).getByRole("link", { name: new RegExp(`^${L.run_intake.go_approve}`) }).getAttribute("href")).toBe(`/projects/${PID_VL}/rules`);
    expect(within(document.querySelector('[data-extra="mappings"]') as HTMLElement).getByText("1 / 2 승인")).toBeTruthy();
    expect(within(document.querySelector('[data-extra="market"]') as HTMLElement).getByText(L.run_intake.market_none)).toBeTruthy();
    expect(await within(document.querySelector('[data-extra="reference"]') as HTMLElement).findByText("VL_누락증빙.pdf")).toBeTruthy();
  });

  it("names the competing versions of a conflict and sends no version choice with the request", async () => {
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs\\:preview`, () =>
        HttpResponse.json({
          inputs: [{ role: "contract", title: "VL_조건서.pdf", version_label: "v2", sha256: "a".repeat(64), is_mock: false }],
          exclusions: [],
          missing: [],
          version_conflicts: [{ role: "contract", candidate_version_ids: ["40000000-0000-4000-8000-000000000001", "40000000-0000-4000-8000-000000000005"] }],
          warnings: [],
        }),
      ),
      http.post(`${MOCK_API_BASE}/v1/runs`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ existing: false, run: readRun("90000000-0000-4000-8000-0000000000f1") }, { status: 201 });
      }),
    );
    render(wrap(<IntakeScreen />));
    await toStep2(PID_VL);
    const list = await waitFor(() => {
      const el = document.querySelector('[data-candidates="contract"]');
      if (!el) throw new Error("candidates missing");
      return el as HTMLElement;
    });
    expect(list.textContent).toContain("VL_조건서.pdf · v2 · 유효 2030-01-01 ~ -");
    expect(list.textContent).toContain("VL_조건서.pdf · v1 · 유효 2029-01-01 ~ 2029-12-31");
    fireEvent.click(screen.getByRole("button", { name: L.run_intake.submit }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(Object.keys(body as unknown as object).sort()).toEqual(["period", "project_id", "reference_date"]);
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
        return HttpResponse.json({ existing: true, run: { id: rid, run_no: "RUN-EX" } }, { status: 200 });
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

describe("run progress", () => {
  async function createdRun(pid = PID_VL): Promise<string> {
    const res = await fetch(`${MOCK_API_BASE}/v1/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_id: pid, period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, reference_date: "2030-06-30" }),
    });
    return ((await res.json()) as { run: { id: string } }).run.id;
  }

  it("folds the nodes into the six stage tiles and logs only the stages it reached", async () => {
    const rid = await createdRun();
    // Pin the first phase: the mock advances on every read and polling runs every 20 ms here,
    // so under a loaded test run a second poll could land before these assertions.
    const firstPhase = readRun(rid);
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () => HttpResponse.json(firstPhase)));
    render(wrap(<ProgressScreen rid={rid} />));
    const panel = await screen.findByRole("region", { name: L.run_progress.steps_title });
    const tiles = Array.from(panel.querySelectorAll("[data-stage]")).map((n) => [n.getAttribute("data-stage"), n.getAttribute("data-state")]);
    // Intake done, the three prep branches running together count as one stage in progress.
    expect(tiles).toEqual([
      ["st_intake", "done"],
      ["st_prep", "on"],
      ["st_rules", "wait"],
      ["st_compare", "wait"],
      ["st_explain", "wait"],
      ["st_publish", "wait"],
    ]);
    const log = within(panel).getByRole("list", { name: L.run_progress.log_title });
    // One line per stage reached; the running stage nests its branches under its own line.
    expect(log.querySelectorAll(":scope > li")).toHaveLength(2);
    expect(within(log).getByText(`${L.run_progress.st_prep} · ${L.run_progress.s_on}`)).toBeTruthy();
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
  });

  it("shows the running stage as alive: what it does, elapsed time from the step start, and each branch", async () => {
    const rid = await createdRun();
    const firstPhase = readRun(rid);
    if (!firstPhase) throw new Error("mock run missing");
    const started = new Date(Date.now() - 75_000).toISOString();
    const steps = firstPhase.steps.map((s) => (s.status === "running" ? { ...s, started_at: started } : s));
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () => HttpResponse.json({ ...firstPhase, steps })));
    render(wrap(<ProgressScreen rid={rid} />));
    const panel = await screen.findByRole("region", { name: L.run_progress.steps_title });
    const live = panel.querySelector('[data-live="st_prep"]') as HTMLElement;
    expect(live).not.toBeNull();
    expect(live.textContent).toContain(L.run_progress.doing_st_prep);
    expect(live.textContent).toMatch(/1분 1[5-9]초 경과/);
    const nodes = Array.from(live.querySelectorAll("[data-node]")).map((n) => [n.getAttribute("data-node"), n.getAttribute("data-state")]);
    expect(nodes).toEqual([
      ["index_clauses", "on"],
      ["map_model", "on"],
      ["prep_actuals", "on"],
    ]);
    expect(live.textContent).toContain(`${L.run_node.index_clauses} · ${L.run_progress.s_on}`);
    // The tile for the running stage carries the moving bar; finished and waiting tiles do not.
    expect(panel.querySelector('[data-stage="st_prep"] span[aria-hidden="true"]')).not.toBeNull();
    expect(panel.querySelector('[data-stage="st_rules"] span[aria-hidden="true"]')).toBeNull();
  });

  it("polls until waiting_review, lists what it did with verdicts, then stops polling", async () => {
    const rid = await createdRun();
    let calls = 0;
    server.events.on("request:start", ({ request }) => {
      if (request.method === "GET" && request.url.endsWith(`/v1/runs/${rid}`)) calls += 1;
    });
    render(wrap(<ProgressScreen rid={rid} />));
    const next = await screen.findByRole("link", { name: L.run_progress.go_findings }, { timeout: 3000 });
    expect(next.getAttribute("href")).toBe(`/runs/${rid}/findings`);
    const activity = screen.getByRole("region", { name: L.run_progress.activity_title });
    await waitFor(() => expect(activity.querySelectorAll("[data-finding]").length).toBeGreaterThan(0));
    expect(activity.querySelector("[data-finding] [data-verdict]")).not.toBeNull();
    const seen = calls;
    await new Promise((r) => setTimeout(r, 150));
    expect(calls).toBe(seen);
    server.events.removeAllListeners();
  });

  it("shows a waiting review step as 사람 검토 · 대기, not as publishing in progress or a finished run", async () => {
    const rid = await createdRun();
    render(wrap(<ProgressScreen rid={rid} />));
    await screen.findByRole("link", { name: L.run_progress.go_findings }, { timeout: 3000 });
    const tile = document.querySelector('[data-stage="st_publish"]') as HTMLElement;
    expect(tile.getAttribute("data-state")).toBe("hold");
    expect(tile.textContent).toContain(L.run_progress.st_review);
    expect(tile.textContent).toContain(L.run_progress.s_wait);
    expect(tile.textContent).not.toContain(L.run_progress.s_on);
    expect(screen.getByText(`${L.run_progress.st_review} · ${L.run_progress.s_wait}`)).toBeTruthy();
    expect(screen.queryByText(L.run_progress.done_note)).toBeNull();
    expect(screen.getByText(L.run_progress.waiting_review_note)).toBeTruthy();
  });

  it("shows the failure reason and stops polling when the run failed", async () => {
    let calls = 0;
    server.use(
      http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () => {
        calls += 1;
        return HttpResponse.json({
          id: "r1", run_no: "RUN-F", project: { id: PID_VL, code: "VL-001", name: "Viking Link" },
          period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, reference_date: "2030-06-30", status: "failed", counts: {},
          created_at: "2030-10-01T09:00:00Z", updated_at: "2030-10-01T09:00:00Z", steps: [], inputs: [], exclusions: [], missing: [],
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
          id: "r2", run_no: "RUN-S", project: { id: PID_VL, code: "VL-001", name: "Viking Link" },
          period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, reference_date: "2030-06-30", status: "waiting_supplement", counts: {},
          created_at: "2030-10-01T09:00:00Z", updated_at: "2030-10-01T09:00:00Z", steps: [], inputs: [], exclusions: [], missing: [], warnings: [],
        }),
      ),
    );
    render(wrap(<ProgressScreen rid="r2" />));
    const links = await screen.findAllByRole("link", { name: L.run_progress.next_supplement });
    // The grey strip under the steps and the closing bar both lead to the documents screen.
    expect(links).toHaveLength(2);
    for (const link of links) expect(link.getAttribute("href")).toBe(`/projects/${PID_VL}/documents`);
  });
});
