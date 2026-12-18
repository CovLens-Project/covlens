import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { server } from "../mocks/server";
import { DETAIL_ROW_LIMIT } from "./(app)/runs/[rid]/findings/format";
import { RID_R1, RID_R2, findingDetail, listFindings } from "../mocks/findings";
import { currentQuery, resetNavigation } from "../mocks/navigation";
import { resetRuns } from "../mocks/runs";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { FindingDetailScreen } from "./(app)/runs/[rid]/findings/[fid]/FindingDetailScreen";
import { FindingsScreen } from "./(app)/runs/[rid]/findings/FindingsScreen";
import { ProgressScreen } from "./(app)/runs/[rid]/progress/ProgressScreen";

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

const idOf = (rid: string, key: string) => listFindings(rid, { input_set_id: null, type: null, state: null }).find((r) => r.item_key === key)!.id;

async function rowFor(title: string) {
  const cell = await screen.findByText(title);
  return cell.closest("tr") as HTMLElement;
}

describe("findings table", () => {
  it("shows verdict counts with the excluded and unevaluated counts", async () => {
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const verdicts = await screen.findByRole("group", { name: L.findings.summary_label });
    for (const v of ["normal", "caution", "suspected_breach", "undeterminable"] as const) {
      expect(within(verdicts).getByText(L.verdict[v])).toBeTruthy();
    }
    expect(verdicts.querySelector('[data-verdict-count="suspected_breach"]')?.textContent).toContain("1");
    expect(verdicts.querySelector('[data-count="excluded"]')?.textContent).toContain("2");
    expect(verdicts.querySelector('[data-count="unevaluated"]')?.textContent).toContain("1");
    // Flags stay on the rows; they are not count tiles.
    expect(verdicts.querySelector("[data-flag]")).toBeNull();
  });

  it("shows the three directions of a row from server values", async () => {
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const row = await rowFor("가용률");
    await waitFor(() => expect(within(row).getByText(L.finding_consistency.mismatch)).toBeTruthy());
    const cells = within(row).getAllByRole("cell").map((c) => c.textContent);
    // The availability item carries an availability_pct calc output, so its ratio values read as percentages.
    expect(cells).toContain("87%");
    expect(cells).toContain("89%");
    expect(cells).toContain("88%");
  });

  it("shows the COD dates in the actual and contract columns and thousands separators in the margin", async () => {
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const cod = await rowFor("상업운전개시일");
    await waitFor(() => expect(within(cod).getByText("2019-11-29")).toBeTruthy());
    expect(within(cod).getByText("2019-06-30")).toBeTruthy();
    // The delay, not a signed margin with a spaced unit ("-152 일"), the same as the detail (I-49).
    expect(cod.textContent).toContain(`${L.findings.cod_delay} 152일`);
    expect(cod.textContent).not.toMatch(/-152|152 일/);
    const av = await rowFor("가용률");
    await waitFor(() => expect(av.textContent).toContain("823,480 MWh (약 588.2시간)"));
  });

  it("puts mock on every row and keeps pending, provisional and human check as marks", async () => {
    render(wrap(<FindingsScreen rid={RID_R2} />));
    await screen.findByText("가용률");
    const rows = screen.getAllByRole("row").filter((r) => r.querySelector("[data-verdict]"));
    expect(rows).toHaveLength(4);
    for (const r of rows) expect(r.querySelector('[data-flag="mock"]')).toBeNull();
    const av = await rowFor("가용률");
    expect(av.querySelector('[data-flag="pending_approval"]')).not.toBeNull();
    expect(av.querySelector('[data-flag="provisional"]')).not.toBeNull();
    expect(av.querySelector('[data-verdict="normal"]')?.textContent).toBe(L.verdict.normal);
    const outage = await rowFor("제외 정전 승인");
    expect(outage.querySelector('[data-flag="human_check"]')).not.toBeNull();
    expect(outage.querySelector('[data-verdict="undeterminable"]')).not.toBeNull();
    // A flag never shows up as a verdict badge.
    expect(document.querySelectorAll('[data-verdict="human_check"]')).toHaveLength(0);
  });

  it("filters on the server and keeps the filter in the URL", async () => {
    render(wrap(<FindingsScreen rid={RID_R2} />));
    await screen.findByText("가용률");
    const breach = screen.getByRole("button", { name: new RegExp(L.verdict.suspected_breach) });
    fireEvent.click(breach);
    await waitFor(() => expect(screen.queryByText("가용률")).toBeNull());
    expect(await screen.findByText("상업운전개시일")).toBeTruthy();
    expect(currentQuery()).toContain("state=suspected_breach");
    expect(breach.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(breach);
    fireEvent.change(screen.getByLabelText(L.findings.filter_type), { target: { value: "deviation" } });
    await screen.findByText("원인 분석: 원인 미확정");
    expect(screen.queryByText("상업운전개시일")).toBeNull();
    expect(currentQuery()).toContain("type=deviation");
  });

  it("restores filters from the URL", async () => {
    resetNavigation(`/runs/${RID_R2}/findings?state=caution`);
    render(wrap(<FindingsScreen rid={RID_R2} />));
    await screen.findByText("원인 분석: 원인 미확정");
    expect(screen.queryByText("가용률")).toBeNull();
    expect(screen.getByRole("button", { name: new RegExp(L.verdict.caution) }).getAttribute("aria-pressed")).toBe("true");
  });

  it("switches to the previous round and shows the before and after change", async () => {
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const link = await screen.findByRole("link", { name: /VL-001-R1/ });
    expect(link.getAttribute("href")).toBe(`/runs/${RID_R1}/findings`);
    fireEvent.click(screen.getByRole("button", { name: /VL-001-R1/ }));
    const row = await rowFor("가용률");
    await waitFor(() => expect(within(row).getByText(`변경: ${L.verdict.undeterminable} → ${L.verdict.normal}`)).toBeTruthy());
    expect(currentQuery()).toContain("compare=1");
    const added = await rowFor("상업운전개시일");
    expect(within(added).getByText(L.findings.prev_new)).toBeTruthy();
  });

  it("shows the earlier round itself without a switch back", async () => {
    resetNavigation(`/runs/${RID_R1}/findings`);
    render(wrap(<FindingsScreen rid={RID_R1} />));
    await screen.findByText("가용률");
    expect(screen.getAllByRole("row").filter((r) => r.querySelector("[data-verdict]"))).toHaveLength(2);
    // The step bar names the run itself; only the previous-round switch must be absent.
    expect(screen.queryByRole("link", { name: new RegExp(L.findings.view_prev.split(" · ")[0] ?? "") })).toBeNull();
  });
});

describe("findings table detail loading", () => {
  it("puts the rule threshold in the contract column and keeps the clause value for consistency", async () => {
    const fid = idOf(RID_R2, "availability");
    const base = findingDetail(fid)!;
    server.use(
      http.get(`${MOCK_API_BASE}/v1/findings/${fid}`, () =>
        HttpResponse.json({ ...base, compliance: { ...base.compliance!, threshold: 80 } }),
      ),
    );
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const row = await rowFor("가용률");
    await waitFor(() => expect(within(row).getAllByRole("cell").map((c) => c.textContent)).toContain("80%"));
    const cells = within(row).getAllByRole("cell").map((c) => c.textContent);
    expect(cells).not.toContain("87%");
    expect(cells).toContain("89%");
  });

  it("marks a row whose detail failed as an error, apart from no value, and retries it", async () => {
    const fid = idOf(RID_R2, "availability");
    let fail = true;
    server.use(
      http.get(`${MOCK_API_BASE}/v1/findings/${fid}`, () => {
        if (fail) return HttpResponse.json({ error: { code: "BOOM", message: "x", details: {} } }, { status: 500 });
        return HttpResponse.json(findingDetail(fid));
      }),
    );
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const row = await rowFor("가용률");
    await waitFor(() => expect(within(row).getAllByText(L.findings.detail_error).length).toBeGreaterThan(0));
    expect(within(row).queryByText("87%")).toBeNull();
    fail = false;
    fireEvent.click(within(row).getByRole("button", { name: L.findings.detail_retry }));
    await waitFor(() => expect(within(row).getByText("87%")).toBeTruthy());
    expect(within(row).queryByText(L.findings.detail_error)).toBeNull();
  });

  it("titles a cross-reference row by its clause, not by the key", async () => {
    const base = listFindings(RID_R2, { input_set_id: null, type: null, state: null })[0]!;
    const items = [{ ...base, title: "xref:7.1(d)", item_key: "xref:7.1(d)" }];
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/${RID_R2}/findings`, () => HttpResponse.json({ items, total: 1 })));
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const row = await rowFor("교차참조 확인 7.1(d)");
    expect(row.textContent).not.toContain("xref:");
  });

  it("folds the rows outside what the run can compute under the computed verdicts", async () => {
    const base = listFindings(RID_R2, { input_set_id: null, type: null, state: null })[0]!;
    const row = (n: number, patch: Partial<typeof base>) => ({ ...base, id: `c1000000-0000-4000-8000-${String(n).padStart(12, "0")}`, ...patch });
    const items = [
      row(1, { title: "산식 없는 조항", item_key: "termination_event", verdict: "undeterminable", reason_codes: ["NO_FORMULA"] }),
      row(2, { title: "가용률 핵심", item_key: "availability_minimum", verdict: "caution", reason_codes: ["MODEL_MISMATCH"] }),
      row(3, { title: "xref:7.1(d)", item_key: "xref:7.1(d)", verdict: "undeterminable", reason_codes: ["NO_EVIDENCE"] }),
      row(4, { title: "정전 해석", item_key: "outage_out_2025_03", verdict: "undeterminable", reason_codes: ["INTERPRETATION_UNRESOLVED"] }),
      row(5, { title: "근거와 결측", item_key: "mixed", verdict: "undeterminable", reason_codes: ["NO_EVIDENCE", "MISSING_INPUT"] }),
    ];
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/${RID_R2}/findings`, () => HttpResponse.json({ items, total: items.length })));
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const fold = (await screen.findByText(L.findings.peripheral_title.replace("{count}", "2"))).closest("details") as HTMLDetailsElement;
    expect(fold.open).toBe(false);
    // Folded: no formula, and the cross-reference row. Still undeterminable with their own reasons.
    expect(within(fold).getByText("산식 없는 조항")).toBeTruthy();
    expect(within(fold).getByText("교차참조 확인 7.1(d)")).toBeTruthy();
    // A data gap on a computable item stays with the computed verdicts, and so does a mixed reason list.
    for (const title of ["가용률 핵심", "정전 해석", "근거와 결측"]) {
      expect(fold.contains(await screen.findByText(title))).toBe(false);
    }
  });

  it("loads details only for the first rows and points the rest to the detail screen", async () => {
    const base = listFindings(RID_R2, { input_set_id: null, type: null, state: null })[0]!;
    const total = DETAIL_ROW_LIMIT + 2;
    const items = Array.from({ length: total }, (_, i) => ({ ...base, id: `b1000000-0000-4000-8000-${String(i).padStart(12, "0")}`, title: `모의 항목 ${i}`, item_key: `mock_${i}` }));
    const asked = new Set<string>();
    server.use(
      http.get(`${MOCK_API_BASE}/v1/runs/${RID_R2}/findings`, () => HttpResponse.json({ items, total })),
      http.get(`${MOCK_API_BASE}/v1/findings/:fid`, ({ params }) => {
        asked.add(String(params.fid));
        return HttpResponse.json(findingDetail(base.id));
      }),
    );
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const last = await rowFor(`모의 항목 ${total - 1}`);
    const first = await rowFor("모의 항목 0");
    await waitFor(() => expect(within(first).getByText("87%")).toBeTruthy());
    expect(asked.size).toBe(DETAIL_ROW_LIMIT);
    expect(within(last).getAllByText(L.findings.detail_over_limit).length).toBeGreaterThan(0);
    expect(within(first).queryByText(L.findings.detail_over_limit)).toBeNull();
  });
});

describe("market indicators on the findings page", () => {
  it("shows the market summary with its source under the table", async () => {
    render(wrap(<FindingsScreen rid={RID_R2} />));
    const panel = await screen.findByRole("region", { name: L.run_progress.market_title });
    expect(panel.textContent).toContain("Elexon Insights");
    expect(panel.textContent).toContain(L.market_indicator.MID);
    expect(panel.textContent).toContain("2030-04-01 ~ 2030-07-01");
    expect(panel.textContent).toMatch(/\(£\/MWh\) · 평균 61\.40 · 최소 38\.10 · 최대 92\.75 · 4,320건/);
  });
});

describe("finding detail", () => {
  it("shows marks, directions and the calc record with server numbers", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "availability")} />));
    const calc = await screen.findByRole("region", { name: L.findings.calc_title });
    expect(within(calc).getByText("mock.availability.v1")).toBeTruthy();
    expect(within(calc).getByText(/버전 v1/)).toBeTruthy();
    const rows = within(calc).getAllByRole("row");
    expect(rows.map((r) => r.textContent).join("|")).toContain("1,925");
    // Source of an input is the described evidence, not a bare id.
    expect(within(calc).getByText(/VL_운영기록\.csv · 7행/)).toBeTruthy();
    expect(within(calc).getAllByText("88").length).toBeGreaterThan(0);
    const head = screen.getByRole("region", { name: L.findings.lead_in_detail });
    for (const flag of ["pending_approval", "provisional"]) expect(head.querySelector(`[data-flag="${flag}"]`)).not.toBeNull();
    expect(head.querySelector('[data-flag="mock"]')).toBeNull();
    expect(head.querySelector('[data-verdict="normal"]')).not.toBeNull();
  });

  it("shows the cause factors as a table, largest first and the residual last, with units and commas", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "cause_analysis")} />));
    const table = await screen.findByRole("table", { name: L.findings.factors_title });
    const rows = within(table).getAllByRole("row").slice(1).map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
    expect(rows).toEqual([
      [L.findings.factor_model_assumption, "365,800 MWh"],
      [L.findings.factor_outage_event.replace("{key}", "OUT-2025-03"), "98,200.5 MWh"],
      [L.findings.factor_outage_event.replace("{key}", "OUT-2025-01"), "41,000 MWh"],
      [L.findings.factor_residual, "152,340 MWh"],
    ]);
    // The ratio reads as a percentage, and the unexplained mark stays.
    expect(screen.getByText(`${L.findings.residual} 40%`)).toBeTruthy();
    expect(document.querySelector('[data-flag="unexplained"]')).not.toBeNull();
  });

  it("draws no factor table when the explanation has no factors", async () => {
    const fid = idOf(RID_R2, "cause_analysis");
    const detail = findingDetail(fid)!;
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json({ ...detail, explanation: { ...detail.explanation!, factors: [] } })));
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={fid} />));
    await screen.findByText(`${L.findings.residual} 40%`);
    expect(screen.queryByRole("table", { name: L.findings.factors_title })).toBeNull();
  });

  it("adds % to the ratio values of the compliance and consistency cards, only when the item's calc says percent", async () => {
    const fid = idOf(RID_R2, "availability");
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={fid} />));
    const head = await screen.findByRole("region", { name: L.findings.lead_in_detail });
    expect(within(head).getByRole("region", { name: L.findings.compare_title }).textContent).toContain("88%");
    expect(within(head).getByRole("region", { name: L.findings.basis_title }).textContent).toContain("87%");
    expect(within(head).getByRole("region", { name: L.findings.assumption_title }).textContent).toContain("89%");
  });

  it("leaves the values bare when no calc output names a percentage", async () => {
    const fid = idOf(RID_R2, "availability");
    const detail = findingDetail(fid)!;
    const strip = (c: NonNullable<typeof detail.calcs>[number]) => ({ ...c, outputs: {} });
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json({ ...detail, calcs: (detail.calcs ?? []).map(strip), compliance: { ...detail.compliance!, calc: strip(detail.compliance!.calc!) } })));
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={fid} />));
    const head = await screen.findByRole("region", { name: L.findings.lead_in_detail });
    expect(within(head).getByRole("region", { name: L.findings.compare_title }).textContent).not.toContain("%");
    expect(within(head).getByRole("region", { name: L.findings.basis_title }).textContent).not.toContain("87%");
  });

  it("hides the calc input table when the record has no input rows", async () => {
    const fid = idOf(RID_R2, "availability");
    const detail = findingDetail(fid)!;
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json({ ...detail, calcs: (detail.calcs ?? []).map((c) => ({ ...c, inputs: [] })), compliance: detail.compliance ? { ...detail.compliance, calc: detail.compliance.calc ? { ...detail.compliance.calc, inputs: [] } : null } : null })));
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={fid} />));
    const calc = await screen.findByRole("region", { name: L.findings.calc_title });
    expect(within(calc).getAllByText("mock.availability.v1").length).toBeGreaterThan(0);
    expect(within(calc).queryByRole("table", { name: L.findings.calc_inputs })).toBeNull();
  });

  it("shows the COD dates and the item's own delay calc as the main record", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "commercial_operation_date")} />));
    const calc = await screen.findByRole("region", { name: L.findings.calc_title });
    const dates = calc.querySelector("dl") as HTMLElement;
    const value = (key: string) => dates.querySelector(`[data-cod="${key}"] dd`)?.textContent;
    expect(value("contract_cod")).toBe("2019-06-30");
    expect(value("actual_cod")).toBe("2019-11-29");
    expect(value("delay_days")).toBe("152일");
    expect(value("termination_from")).toBe(`2020-06-30 (${L.findings.cod_not_reached})`);
    expect(value("change_limit")).toBe(`2022-06-30 (${L.findings.cod_within})`);
    // The first stored record was the termination one; the main record is still the delay formula.
    const records = [...calc.querySelectorAll("[data-calc]")].map((e) => e.getAttribute("data-calc"));
    expect(records[0]).toBe("at.cod_delay_days");
    expect(records).toEqual(["at.cod_delay_days", "at.termination_right_date", "at.cod_change_limit"]);
    expect(within(calc).getByText(L.findings.calc_other)).toBeTruthy();
    // Formula and value names are Korean; no dotted id or snake_case name reaches the screen.
    expect(calc.querySelector('[data-calc="at.cod_delay_days"]')?.textContent).toContain(L.formula_name["at.cod_delay_days"]);
    expect(within(calc).getByText(`${L.calc_value.delay_days}:`, { exact: false })).toBeTruthy();
    expect(within(calc).getByText(L.formula_name["at.termination_right_date"])).toBeTruthy();
    expect(calc.textContent).not.toMatch(/at\.cod_|termination_request_from|delay_days|latest_changed_cod/);
  });

  it("summarises a COD item with dates and delay days, not 0 and -152 days", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "commercial_operation_date")} />));
    const head = await screen.findByRole("region", { name: L.findings.lead_in_detail });
    const card = within(head).getByRole("region", { name: L.findings.compare_title });
    const basis = within(head).getByRole("region", { name: L.findings.basis_title });
    expect(basis.textContent).toContain("2019-06-30");
    expect(card.textContent).toContain("2019-11-29");
    expect(card.textContent).toContain(`${L.findings.cod_delay}: 152일`);
    expect(card.textContent).not.toContain(L.findings.margin);
    expect(head.textContent).not.toMatch(/\bdays\b|\bhours\b|\bmonths\b|-152/);
  });

  it("does not show the item key under the title and names the calc inputs and outputs", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "availability")} />));
    const head = await screen.findByRole("region", { name: L.findings.lead_in_detail });
    expect(head.querySelector("h1")?.textContent).toBe("가용률");
    const calc = await screen.findByRole("region", { name: L.findings.calc_title });
    expect(within(calc).getByText(L.formula_name["vl.margin_to_min"])).toBeTruthy();
    expect(calc.textContent).toContain(L.calc_value.margin_mwh);
    expect(calc.textContent).toContain(L.calc_value.full_outage_hours);
    expect(calc.textContent).not.toMatch(/margin_mwh|full_outage_hours|vl\.margin_to_min/);
  });

  it("groups thousands and shows the full-outage hours beside the margin", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "availability")} />));
    const head = await screen.findByRole("region", { name: L.findings.lead_in_detail });
    expect(head.textContent).toContain("823,480 MWh");
    expect(head.textContent).toContain("(약 588.2시간)");
    expect(head.textContent).not.toContain("823480");
  });

  it("renders each evidence kind and a page image only when a signed URL came", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "availability")} />));
    const ev = await screen.findByRole("region", { name: L.findings.evidence_title });
    for (const kind of ["clause", "model_cell", "actual_row", "document", "calc"]) expect(ev.querySelector(`[data-evidence-kind="${kind}"]`)).not.toBeNull();
    expect(within(ev).getByText(/Inputs!B2/)).toBeTruthy();
    expect(within(ev).getByText(/Clause 4.2/)).toBeTruthy();
    expect(within(ev).getByText(/조건 A에서/)).toBeTruthy();
    expect(within(ev).getByRole("img").getAttribute("src")).toContain("/pages/1.png");
    expect(within(ev).getAllByTestId("bbox")).toHaveLength(1);
  });

  it("shows no page image for a document that cannot be redistributed", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "excused_outage")} />));
    const ev = await screen.findByRole("region", { name: L.findings.evidence_title });
    expect(within(ev).getAllByText(/Clause 3.1/).length).toBeGreaterThan(0);
    expect(within(ev).queryByRole("img")).toBeNull();
    expect(within(ev).queryByText(new RegExp(L.clause_view.not_redistributable.slice(0, 12)))).toBeNull();
  });

  it("explains an undeterminable verdict with reason labels and keeps its marks", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "excused_outage")} />));
    const reason = await screen.findByRole("note", { name: L.findings.reason_title });
    expect(within(reason).getByText(L.reason_code.NO_EVIDENCE)).toBeTruthy();
    expect(within(reason).getByText(L.reason_code.VERSION_CONFLICT)).toBeTruthy();
    const head = screen.getByRole("region", { name: L.findings.lead_in_detail });
    expect(head.querySelector('[data-flag="mock"]')).toBeNull();
    expect(head.querySelector('[data-flag="human_check"]')).not.toBeNull();
  });

  it("shows hypotheses with outcomes, questions and the unexplained mark", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "cause_analysis")} />));
    const sec = await screen.findByRole("region", { name: L.findings.explain_title });
    for (const o of ["supported", "refuted", "no_evidence", "uncertain"] as const) {
      expect(sec.querySelector(`[data-outcome="${o}"]`)?.textContent).toContain(L.hypothesis_outcome[o]);
    }
    expect(within(sec).getByText("정전 기록과 승인된 제외 정전 증빙을 확인해 주세요.")).toBeTruthy();
    expect(sec.querySelector('[data-flag="unexplained"]')).not.toBeNull();
  });

  it("previews each interpretation result and says it is not final", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf(RID_R2, "commercial_operation_date")} />));
    const sec = await screen.findByRole("region", { name: L.findings.interp_title });
    const a = sec.querySelector('[data-interpretation="해석 A"]') as HTMLElement;
    const b = sec.querySelector('[data-interpretation="해석 B"]') as HTMLElement;
    expect(a.querySelector('[data-verdict="suspected_breach"]')).not.toBeNull();
    expect(b.querySelector('[data-verdict="normal"]')).not.toBeNull();
    expect(within(sec).getByText(L.findings.interp_note)).toBeTruthy();
  });

  it("shows the empty-state text when a finding has no calc and no interpretation", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R1} fid={findingDetail(idOf(RID_R1, "excused_outage"))!.id} />));
    await screen.findByRole("region", { name: L.findings.calc_title });
    expect(screen.getByText(L.findings.calc_none)).toBeTruthy();
    expect(screen.queryByRole("region", { name: L.findings.interp_title })).toBeNull();
  });
});

describe("progress link", () => {
  it("links the stopped run to its findings table", async () => {
    render(wrap(<ProgressScreen rid={RID_R2} />));
    const link = await screen.findByRole("link", { name: L.run_progress.go_findings });
    expect(link.getAttribute("href")).toBe(`/runs/${RID_R2}/findings`);
  });
});
