import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS, errorBody } from "../mocks/handlers";
import { PID_AT, PID_VL } from "../mocks/data";
import { RID_FAILED, RID_R1, RID_R2 } from "../mocks/findings";
import { currentQuery, resetNavigation } from "../mocks/navigation";
import { resetRuns } from "../mocks/runs";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { ActualsScreen } from "./(app)/projects/[pid]/actuals/ActualsScreen";
import { TABLE_ROW_LIMIT } from "./(app)/projects/[pid]/actuals/Series";
import { RulesScreen } from "./(app)/projects/[pid]/rules/RulesScreen";
import { MappingDetailScreen } from "./(app)/projects/[pid]/rules/mappings/[mid]/MappingDetailScreen";
import { CoveragePanel, MarketPanel } from "./(app)/runs/RunCoverage";
import { ProgressScreen } from "./(app)/runs/[rid]/progress/ProgressScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));
vi.mock("../lib/polling", () => ({ POLL_INTERVAL_MS: 20 }));

const L = LABELS_KO;
const MID_FORMULA = "b0000000-0000-4000-8000-000000000002";

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetRuns();
  resetNavigation(`/projects/${PID_VL}/rules`);
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

describe("mapping detail", () => {
  it("lists only the newest mapping per metric, each linking to its detail", async () => {
    resetNavigation(`/projects/${PID_VL}/rules?tab=mappings`);
    render(wrap(<RulesScreen pid={PID_VL} />));
    const link = await screen.findByRole("link", { name: "보고 기한" });
    expect(link.getAttribute("href")).toBe(`/projects/${PID_VL}/rules/mappings/${MID_FORMULA}`);
    // The mapping table itself (header and three newest mappings); the consistency table above it is separate.
    expect(within(link.closest("table") as HTMLElement).getAllByRole("row")).toHaveLength(4);
    expect(screen.queryByText("VL_모델 Inputs!B1")).toBeNull();
  });

  it("shows value, cell, formula trace with an unresolved reference, and the approval record", async () => {
    render(wrap(<MappingDetailScreen pid={PID_VL} mid={MID_FORMULA} />));
    expect(await screen.findByText("=Inputs!B3+Inputs!B4")).toBeTruthy();
    expect(screen.getByText("VL_모델 Inputs!B5")).toBeTruthy();
    expect(screen.getByText(L.mappings.approved_note)).toBeTruthy();
    const refs = screen.getByRole("region", { name: L.mappings.formula_title });
    expect(within(refs).getByText(new RegExp(L.mappings.ref_unresolved))).toBeTruthy();
    expect(within(refs).getByText(/VL_모델 Inputs!B3 · 기본 기한 · 8 일/)).toBeTruthy();
    expect(within(screen.getByRole("region", { name: L.mappings.approvals_title })).getByText(new RegExp(L.approval_scope.long_term))).toBeTruthy();
    expect(document.body.textContent).not.toContain("모의");
  });

  it("proposed mapping carries the pending-approval badge and a plain cell says it has no formula", async () => {
    render(wrap(<MappingDetailScreen pid={PID_VL} mid="b0000000-0000-4000-8000-000000000001" />));
    expect(await screen.findByText(L.mappings.proposed_note)).toBeTruthy();
    expect(screen.getAllByText(L.flag.pending_approval).length).toBeGreaterThan(0);
    expect(screen.getByText(L.mappings.no_formula)).toBeTruthy();
  });

  it("lists the newest rule that judges the mapping's metric, linking to the rule", async () => {
    render(wrap(<MappingDetailScreen pid={PID_VL} mid="b0000000-0000-4000-8000-000000000001" />));
    const used = await screen.findByRole("region", { name: L.mappings.used_by_title });
    const rows = within(used).getAllByRole("row").slice(1);
    // AV-01 has two versions in the mock; only the newest (reused, 87%) shows, not the older reviewer revision (85%).
    expect(rows).toHaveLength(1);
    expect(within(rows[0]!).getByText(L.mappings.link_metric)).toBeTruthy();
    expect(within(rows[0]!).getByText(L.rule_status.reused)).toBeTruthy();
    expect(rows[0]!.textContent).toContain("87%");
    expect(rows[0]!.textContent).not.toContain("85%");
    expect(within(rows[0]!).getByRole("link").getAttribute("href")).toMatch(new RegExp(`^/projects/${PID_VL}/rules/[0-9a-f-]+$`));
  });

  it("marks a rule that reads the mapping only as an input, with its basis clause", async () => {
    render(wrap(<MappingDetailScreen pid={PID_VL} mid="b0000000-0000-4000-8000-000000000003" />));
    const used = await screen.findByRole("region", { name: L.mappings.used_by_title });
    const rows = within(used).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(1);
    expect(within(rows[0]!).getByText(L.mappings.link_input)).toBeTruthy();
    expect(rows[0]!.textContent).toContain("제외 정전 적용 요건");
    expect(rows[0]!.textContent).toContain("VL_누락증빙.pdf B");
  });

  it("says so when no rule uses the mapping", async () => {
    server.use(
      http.get(`${MOCK_API_BASE}/v1/mappings/:mid`, () =>
        HttpResponse.json({ id: MID_FORMULA, project_id: PID_VL, metric: "보고 기한", sheet: "S", cell: "A1", status: "approved", definition_note: null, is_mock: false, used_by: [] }),
      ),
    );
    render(wrap(<MappingDetailScreen pid={PID_VL} mid={MID_FORMULA} />));
    const used = await screen.findByRole("region", { name: L.mappings.used_by_title });
    expect(within(used).getByText(L.mappings.used_by_empty)).toBeTruthy();
  });

  it("maps MAPPING_NOT_FOUND to its label", async () => {
    render(wrap(<MappingDetailScreen pid={PID_VL} mid="b0000000-0000-4000-8000-0000000000ff" />));
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_error.MAPPING_NOT_FOUND);
  });
});

describe("alert policy", () => {
  it("shows the policy values read only", async () => {
    resetNavigation(`/projects/${PID_VL}/rules?tab=alert_policy`);
    render(wrap(<RulesScreen pid={PID_VL} />));
    expect(await screen.findByText(L.rules.config_vl)).toBeTruthy();
    expect(screen.getByText("5%")).toBeTruthy();
    expect(screen.getByText(`${L.market_indicator.MID}, ${L.market_indicator.SYSTEM_PRICE}`)).toBeTruthy();
    expect(screen.getByText("계획 정전")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /저장|수정/ })).toBeNull();
  });

  it("shows 'not applicable' for every null or empty cell", async () => {
    resetNavigation(`/projects/${PID_AT}/rules?tab=alert_policy`);
    render(wrap(<RulesScreen pid={PID_AT} />));
    expect(await screen.findByText(L.rules.config_generic)).toBeTruthy();
    expect(screen.getAllByText(L.rules.not_applicable)).toHaveLength(3);
  });
});

describe("actuals series and outages", () => {
  it("draws the series, lists the outages and sends metric, from and to to the server", async () => {
    const seen: Record<string, string | null>[] = [];
    server.events.on("request:start", ({ request }) => {
      const u = new URL(request.url);
      if (u.pathname.endsWith("/actuals")) seen.push({ metric: u.searchParams.get("metric"), from: u.searchParams.get("from"), to: u.searchParams.get("to") });
    });
    render(wrap(<ActualsScreen pid={PID_VL} />));
    expect(await screen.findAllByTestId("series-chart")).toHaveLength(2);
    expect(screen.getByText("OUT-001")).toBeTruthy();
    expect(screen.getByText("OUT-002")).toBeTruthy();
    // 180 daily points: the point table gives way to the server's monthly table.
    expect(await screen.findByText(L.projects.series_monthly_note)).toBeTruthy();
    expect(screen.queryByText(L.projects.col_ts)).toBeTruthy(); // the 6-point outage_hours metric keeps its point table
    fireEvent.change(screen.getByLabelText(L.projects.f_metric), { target: { value: "outage_hours" } });
    fireEvent.change(screen.getByLabelText(L.projects.f_from), { target: { value: "2030-04-02" } });
    fireEvent.change(screen.getByLabelText(L.projects.f_to), { target: { value: "2030-04-04" } });
    await waitFor(() => expect(seen).toContainEqual({ metric: "outage_hours", from: "2030-04-02", to: "2030-04-04" }));
    expect(currentQuery()).toBe("metric=outage_hours&from=2030-04-02&to=2030-04-04");
    await waitFor(() => expect(screen.getAllByTestId("series-chart")).toHaveLength(1));
    expect(screen.getByText(L.projects.outages_empty)).toBeTruthy();
    server.events.removeAllListeners();
  });
});

function pointsOf(metric: string, unit: string, n: number, value: (i: number) => string) {
  return Array.from({ length: n }, (_, i) => ({ document_version_id: "x", metric, ts: new Date(Date.UTC(2030, 0, 1 + i)).toISOString(), value: value(i), unit, flags: null }));
}

function serveActuals(series: ReturnType<typeof pointsOf>, buckets: Record<string, unknown>[]) {
  const seen: (string | null)[] = [];
  server.use(
    http.get(`${MOCK_API_BASE}/v1/projects/:pid/actuals`, ({ request }) => {
      const bucket = new URL(request.url).searchParams.get("bucket");
      seen.push(bucket);
      return HttpResponse.json({ items: [], total: 0, outages: [], series: bucket === "month" ? [] : series, buckets: bucket === "month" ? buckets : [] });
    }),
  );
  return seen;
}

describe("actuals monthly table", () => {
  it("shows a date-valued metric as its date, with no clock time", async () => {
    const series = [{ document_version_id: "x", metric: "contract_cod", ts: "2019-06-30T00:00:00Z", value: null, unit: null, flags: { date: "2019-06-30" } }];
    serveActuals(series as unknown as ReturnType<typeof pointsOf>, []);
    render(wrap(<ActualsScreen pid={PID_VL} />));
    await waitFor(() => expect(document.querySelector('[data-metric="contract_cod"]')).not.toBeNull());
    const cells = within(document.querySelector('[data-metric="contract_cod"]') as HTMLElement).getAllByRole("cell");
    expect(cells.map((c) => c.textContent)).toEqual(["2019-06-30", "2019-06-30"]);
    expect(document.body.textContent).not.toMatch(/오전 09:00/);
  });

  it("keeps the point table and asks no monthly query at 24 points or fewer", async () => {
    const seen = serveActuals(pointsOf("availability", "%", TABLE_ROW_LIMIT, () => "90"), []);
    render(wrap(<ActualsScreen pid={PID_VL} />));
    expect(await screen.findAllByText("90 %")).toHaveLength(TABLE_ROW_LIMIT);
    expect(screen.getByText(L.projects.col_ts)).toBeTruthy();
    expect(screen.queryByText(L.projects.col_month)).toBeNull();
    expect(seen).not.toContain("month");
  });

  it("shows the monthly table above 24 points, summing energy with grouped digits and server strings untouched", async () => {
    const seen = serveActuals(pointsOf("generation", "MWh", TABLE_ROW_LIMIT + 1, () => "1000"), [
      { metric: "generation", month: "2030-01", unit: "MWh", count: 25, sum: "1234567.50", mean: "49382.7000", min: "1000", max: "1000" },
    ]);
    render(wrap(<ActualsScreen pid={PID_VL} />));
    expect(await screen.findByText("1,234,567.50 MWh")).toBeTruthy();
    expect(screen.getByText("2030-01")).toBeTruthy();
    expect(screen.getByText(L.projects.col_value_sum)).toBeTruthy();
    expect(screen.queryByText(L.projects.col_value_mean)).toBeNull();
    expect(screen.queryByText(L.projects.col_ts)).toBeNull();
    expect(screen.getByTestId("series-chart")).toBeTruthy();
    expect(seen).toContain("month");
  });

  it("shows the mean for a percent unit", async () => {
    serveActuals(pointsOf("availability", "%", TABLE_ROW_LIMIT + 1, () => "88"), [
      { metric: "availability", month: "2030-01", unit: "%", count: 31, sum: "2728", mean: "88.0000", min: "88", max: "88" },
    ]);
    render(wrap(<ActualsScreen pid={PID_VL} />));
    expect(await screen.findByText("88.0000 %")).toBeTruthy();
    expect(screen.getByText(L.projects.col_value_mean)).toBeTruthy();
    expect(screen.queryByText("2,728 %")).toBeNull();
  });

  it("says it is loading, not that there are no values, while the month query is out", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => (release = r));
    const series = pointsOf("generation", "MWh", TABLE_ROW_LIMIT + 1, () => "1000");
    server.use(
      http.get(`${MOCK_API_BASE}/v1/projects/:pid/actuals`, async ({ request }) => {
        if (new URL(request.url).searchParams.get("bucket") !== "month") return HttpResponse.json({ items: [], total: 0, outages: [], series, buckets: [] });
        await gate;
        return HttpResponse.json({ items: [], total: 0, outages: [], series: [], buckets: [{ metric: "generation", month: "2030-01", unit: "MWh", count: 25, sum: "25000", mean: "1000", min: "1000", max: "1000" }] });
      }),
    );
    render(wrap(<ActualsScreen pid={PID_VL} />));
    const panel = await screen.findByRole("region", { name: L.projects.series_title });
    expect(await within(panel).findByRole("status")).toBeTruthy();
    expect(within(panel).queryByText(L.projects.series_empty)).toBeNull();
    release();
    expect(await screen.findByText("25,000 MWh")).toBeTruthy();
    expect(within(panel).queryByRole("status")).toBeNull();
  });

  it("shows an alert when the month query fails", async () => {
    const series = pointsOf("generation", "MWh", TABLE_ROW_LIMIT + 1, () => "1000");
    server.use(
      http.get(`${MOCK_API_BASE}/v1/projects/:pid/actuals`, ({ request }) =>
        new URL(request.url).searchParams.get("bucket") === "month"
          ? HttpResponse.json(errorBody("INTERNAL", "boom"), { status: 500 })
          : HttpResponse.json({ items: [], total: 0, outages: [], series, buckets: [] }),
      ),
    );
    render(wrap(<ActualsScreen pid={PID_VL} />));
    const panel = await screen.findByRole("region", { name: L.projects.series_title });
    expect(await within(panel).findByRole("alert")).toBeTruthy();
    expect(within(panel).queryByText(L.projects.series_empty)).toBeNull();
  });

  it("answers bucket=month from the mock server with months for the long metric only", async () => {
    render(wrap(<ActualsScreen pid={PID_VL} />));
    expect(await screen.findByText("2030-04")).toBeTruthy();
    expect(screen.getByText(L.projects.col_value_mean)).toBeTruthy();
  });
});

describe("run retry", () => {
  it("shows the failure reason, retries and restarts the polling until the run stops again", async () => {
    let posted = 0;
    server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && request.url.endsWith(":retry")) posted += 1;
    });
    render(wrap(<ProgressScreen rid={RID_FAILED} />));
    expect(await screen.findByText("대조 단계에서 계산 입력을 읽지 못했습니다.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: L.run_progress.retry }));
    await waitFor(() => expect(posted).toBe(1));
    await waitFor(() => expect(screen.queryByRole("button", { name: L.run_progress.retry })).toBeNull());
    expect(screen.queryByText(L.run_progress.failed_title)).toBeNull();
    server.events.removeAllListeners();
  });

  it("shows the label for 409 RUN_NOT_FAILED and keeps the button", async () => {
    server.use(http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:retry`, () => HttpResponse.json(errorBody("RUN_NOT_FAILED", "Run has not failed"), { status: 409 })));
    render(wrap(<ProgressScreen rid={RID_FAILED} />));
    fireEvent.click(await screen.findByRole("button", { name: L.run_progress.retry }));
    await waitFor(() => expect(screen.getAllByRole("alert").some((a) => a.textContent === L.api_error.RUN_NOT_FAILED)).toBe(true));
    expect(screen.getByRole("button", { name: L.run_progress.retry })).toBeTruthy();
  });
});

describe("coverage and market indicators", () => {
  it("shows the coverage summary and the provider attribution text as given", async () => {
    render(
      wrap(
        <>
          <CoveragePanel rid={RID_R2} />
          <MarketPanel rid={RID_R2} />
        </>,
      ),
    );
    expect(await screen.findByRole("region", { name: L.run_progress.coverage_title })).toBeTruthy();
    expect(screen.getByText("조항 종류 4개 · 규칙이 빠진 종류 1개")).toBeTruthy();
    expect(await screen.findByText("Contains BMRS data © Elexon Limited copyright and database right 2030.")).toBeTruthy();
    expect(screen.getByText(/APX 시장 지수\(£\/MWh\) · 평균 61\.40/)).toBeTruthy();
    // Source and indicator show as names, not codes.
    expect(screen.getByText("출처 Elexon Insights · 지표 시장 지수 가격(MID) · 가져온 시각 07-01 18:00")).toBeTruthy();
    expect(screen.getByText(L.run_progress.market_note)).toBeTruthy();
    expect(screen.queryByText("elexon")).toBeNull();
  });

  it("shows clause types and slot states in Korean", async () => {
    const { container } = render(wrap(<CoveragePanel rid={RID_R2} />));
    await screen.findByRole("region", { name: L.run_progress.coverage_title });
    const text = container.textContent ?? "";
    expect(text).toContain(L.clause_type.interconnector_availability);
    expect(text).toContain(L.clause_type.change_in_law);
    expect(text).toContain(`${L.clause_type.change_in_law} ${L.slot_status.missing} (${L.slot_reason.no_evidence})`);
    expect(text).toContain(`${L.slot_name.availability_minimum} ${L.slot_status.needs_human}`);
    for (const code of ["change_in_law", "availability_minimum", "cod_termination_right", "needs_human", "reference_only", "no_evidence", "interconnector_availability"]) expect(text).not.toContain(code);
  });

  it("never nests brackets in a slot cell", async () => {
    const { container } = render(wrap(<CoveragePanel rid={RID_R2} />));
    await screen.findByRole("region", { name: L.run_progress.coverage_title });
    const text = container.textContent ?? "";
    expect(text).toContain(`${L.slot_name.cod_termination_right} ${L.slot_status.needs_human} · ${L.slot_reason.reference_only}`);
    expect(text).not.toContain(`(${L.slot_reason.reference_only})`);
  });

  it("says so when the run could not fetch market prices, and stays quiet otherwise", async () => {
    const warned = render(wrap(<MarketPanel rid={RID_R1} unavailable />));
    expect(await screen.findByText(L.run_progress.market_unavailable)).toBeTruthy();
    warned.unmount();
    const quiet = render(wrap(<MarketPanel rid={RID_R1} />));
    await new Promise((r) => setTimeout(r, 50));
    expect(quiet.container.querySelector("section")).toBeNull();
  });

  it("hides both blocks on COVERAGE_NOT_FOUND and on an empty snapshot list", async () => {
    const { container } = render(
      wrap(
        <>
          <CoveragePanel rid={RID_R1} />
          <MarketPanel rid={RID_R1} />
        </>,
      ),
    );
    await new Promise((r) => setTimeout(r, 50));
    await waitFor(() => expect(container.querySelector("section")).not.toBeNull()); // R1 has coverage but no market
    expect(screen.queryByRole("region", { name: L.run_progress.market_title })).toBeNull();
    cleanup();
    const other = render(wrap(<CoveragePanel rid="90000000-0000-4000-8000-0000000000ee" />));
    await new Promise((r) => setTimeout(r, 50));
    expect(other.container.querySelector("section")).toBeNull();
  });
});
