import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { RID_R2, findingDetail, listFindings } from "../mocks/findings";
import { resetNavigation } from "../mocks/navigation";
import { resetRuns } from "../mocks/runs";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { FindingDetailScreen } from "./(app)/runs/[rid]/findings/[fid]/FindingDetailScreen";
import { ProgressScreen } from "./(app)/runs/[rid]/progress/ProgressScreen";
import { AuditScreen } from "./(app)/runs/[rid]/audit/AuditScreen";
import { PID_VL } from "../mocks/data";
import { OutagesPanel, SeriesPanel } from "./(app)/projects/[pid]/actuals/Series";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));
vi.mock("../lib/polling", () => ({ POLL_INTERVAL_MS: 20 }));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetRuns();
  resetNavigation(`/runs/${RID_R2}/findings`);
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

const idOf = (key: string) => listFindings(RID_R2, { input_set_id: null, type: null, state: null }).find((r) => r.item_key === key)!.id;

describe("calc record table", () => {
  it("has no unit or source column when no input carries one, by record or by name", async () => {
    const detail = findingDetail(idOf("availability"))!;
    const bare = (c: NonNullable<typeof detail.calcs>[number]) => ({ ...c, inputs: c.inputs.map((i, n) => ({ ...i, name: `input${n}`, unit: null, evidence_id: null })) });
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json({ ...detail, calcs: (detail.calcs ?? []).map(bare), compliance: detail.compliance ? { ...detail.compliance, calc: detail.compliance.calc ? bare(detail.compliance.calc) : null } : null })));
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf("availability")} />));
    const tables = await screen.findAllByRole("table", { name: L.findings.calc_inputs });
    for (const table of tables) {
      expect(within(table).queryByText(L.findings.input_unit)).toBeNull();
      expect(within(table).queryByText(L.findings.input_source)).toBeNull();
      expect(within(table).getByText(L.findings.input_value)).toBeTruthy();
    }
  });

  it("reads the unit from the input name when the record stores none", async () => {
    const detail = findingDetail(idOf("availability"))!;
    const named = (c: NonNullable<typeof detail.calcs>[number]) => ({ ...c, inputs: [{ name: "rated_capacity_mw", value: 1400, unit: null, evidence_id: null }, { name: "outage_mwh", value: 10, unit: null, evidence_id: null }] });
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json({ ...detail, calcs: (detail.calcs ?? []).map(named), compliance: detail.compliance ? { ...detail.compliance, calc: detail.compliance.calc ? named(detail.compliance.calc) : null } : null })));
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf("availability")} />));
    const [table] = await screen.findAllByRole("table", { name: L.findings.calc_inputs });
    expect(within(table!).getByText(L.findings.input_unit)).toBeTruthy();
    expect(within(table!).getByText("MW")).toBeTruthy();
    expect(within(table!).getByText("MWh")).toBeTruthy();
    expect(within(table!).queryByText(L.findings.input_source)).toBeNull();
  });

  it("keeps the unit column when an input has a unit", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf("availability")} />));
    const tables = await screen.findAllByRole("table", { name: L.findings.calc_inputs });
    expect(within(tables[0]!).getByText(L.findings.input_unit)).toBeTruthy();
  });
});

describe("a COD delay without the delay record", () => {
  it("shows the actual value with its day unit", async () => {
    const fid = idOf("commercial_operation_date");
    const detail = findingDetail(fid)!;
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json({ ...detail, calcs: [], compliance: { ...detail.compliance, calc: null } })));
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={fid} />));
    const card = (await screen.findByRole("region", { name: L.findings.compare_title })) as HTMLElement;
    expect(card.textContent).toContain("152일");
    expect(card.textContent).not.toMatch(/152(?!일)/);
  });
});

describe("actuals numbers", () => {
  it("groups the digits of points and outage energy", () => {
    const point = { metric: "actual_generation", ts: "2030-04-01T00:00:00Z", value: "823480.5", unit: "MWh", flags: {} };
    render(<SeriesPanel series={[point] as never} />);
    expect(screen.getByText("823,480.5 MWh")).toBeTruthy();
    cleanup();
    const outage = { id: "o1", outage_id: "OUT-1", start_ts: "2030-04-01T00:00:00Z", end_ts: "2030-04-02T00:00:00Z", energy_mwh: "98200.5" };
    render(<OutagesPanel outages={[outage] as never} />);
    expect(screen.getByText("98,200.5")).toBeTruthy();
  });
});

const RUN = {
  id: "r1", run_no: "RUN-G12", project: { id: PID_VL, code: "VL-001", name: "Viking Link" },
  period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, reference_date: "2030-06-30", counts: {},
  created_at: "2030-10-01T09:00:00Z", updated_at: "2030-10-01T09:00:00Z", inputs: [], exclusions: [], missing: [], warnings: [],
};

describe("a failed run", () => {
  it("names the step it stopped at when no failure message was stored", async () => {
    const steps = [
      { node: "intake", label: "intake", stage: 1, status: "done" },
      { node: "publish", label: "publish", stage: 6, status: "failed" },
    ];
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () => HttpResponse.json({ ...RUN, status: "failed", steps })));
    render(wrap(<ProgressScreen rid="r1" />));
    const box = await screen.findByRole("alert", { name: L.run_progress.failed_title });
    expect(box.textContent).toContain(`${L.run_node.publish} 단계에서 멈췄습니다`);
    expect(box.textContent).not.toContain(L.run_progress.failed_none);
  });

  it("falls back to the step still running when none is marked failed", async () => {
    const steps = [
      { node: "intake", label: "intake", stage: 1, status: "done" },
      { node: "compare", label: "compare", stage: 4, status: "running" },
    ];
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () => HttpResponse.json({ ...RUN, status: "failed", steps })));
    render(wrap(<ProgressScreen rid="r1" />));
    const box = await screen.findByRole("alert", { name: L.run_progress.failed_title });
    expect(box.textContent).toContain(`${L.run_node.compare} 단계에서 멈췄습니다`);
  });
});

describe("audit events", () => {
  it("lists events that repeat in the same second without a duplicate key warning", async () => {
    const event = { actor: "system:explain", at: "2030-10-01T09:00:00Z", event: "hypothesis_check", target: "f1", data: {} };
    server.use(
      http.get(`${MOCK_API_BASE}/v1/runs/:rid/audit`, () =>
        HttpResponse.json({ events: [event, event], input_sets: [], llm_calls: [], rule_version_ids: [], previous_run: null, next_run: null }),
      ),
    );
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(wrap(<AuditScreen rid={RID_R2} />));
    expect((await screen.findAllByText(L.audit_event.hypothesis_check)).length).toBe(2);
    expect(spy.mock.calls.flat().join(" ")).not.toContain("same key");
    spy.mockRestore();
  });
});
