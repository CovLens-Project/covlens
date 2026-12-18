import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { PID_VL, RID_NEEDS_HUMAN, RID_PENDING, RID_REUSED,
  latestRules, RID_REVISED, RID_RUN_APPROVED } from "../mocks/data";
import { currentQuery, resetNavigation } from "../mocks/navigation";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { RulesScreen } from "./(app)/projects/[pid]/rules/RulesScreen";
import { RuleDetailScreen } from "./(app)/projects/[pid]/rules/[rvid]/RuleDetailScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetNavigation(`/projects/${PID_VL}/rules`);
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

describe("rules list", () => {
  it("shows rule cards grouped into open and finished, with status chips and counts", async () => {
    render(wrap(<RulesScreen pid={PID_VL} />));
    const link = await screen.findByRole("link", { name: "가용률" });
    expect(link.getAttribute("href")).toBe(`/projects/${PID_VL}/rules/${RID_REUSED}`);
    const card = link.closest("[data-rule]") as HTMLElement;
    expect(within(card).getByText("AV-01")).toBeTruthy();
    expect(within(card).getByText("87% 이상")).toBeTruthy();
    expect(card.querySelector('[data-flag="mock"]')).toBeNull();
    expect(screen.getByText(L.rules.group_first)).toBeTruthy();
    expect(screen.getByText(L.rules.group_done)).toBeTruthy();
    expect(screen.getByRole("button", { name: new RegExp(`^${L.rules.status_all}`) }).textContent).toContain(String(latestRules(PID_VL).length));
  });

  it("counts a pending rule with a live long-term approval as confirmed, like the asset badge", async () => {
    const approval = { approved_by: "u", approved_at: "2030-06-01T09:00:00Z", run_id: null, revoked_reason: null };
    const items = latestRules(PID_VL)
      .filter((x) => x.formula_id)
      .map((x) => ({ ...x, status: "pending_approval" as const, approvals: [approval] }));
    server.use(http.get(`${MOCK_API_BASE}/v1/projects/:pid/rules`, () => HttpResponse.json({ items, total: items.length })));
    render(wrap(<RulesScreen pid={PID_VL} />));
    const remaining = await screen.findByTestId("rules-remaining");
    expect(remaining.querySelector("b")?.textContent).toBe("0");
    expect(remaining.textContent).toContain(`${items.length}`);
    expect(document.querySelectorAll('[data-rule-status="approved"]').length).toBe(items.length);
    expect(document.querySelector('[data-flag="pending_approval"]')).toBeNull();
    expect(document.querySelector('[data-chip="approved"]')?.textContent).toContain(`${items.length}`);
    // Approved rules are not waiting, so no 승인 대기 chip counts them.
    expect(screen.queryByRole("button", { name: new RegExp(`^${L.rule_status.pending_approval}`) })).toBeNull();
  });

  it("folds rules with no formula under the reference group and names them by clause type, not metric", async () => {
    render(wrap(<RulesScreen pid={PID_VL} />));
    await screen.findByRole("link", { name: "가용률" });
    const folded = document.querySelector('details[data-group="reference"]') as HTMLDetailsElement;
    expect(folded).toBeTruthy();
    expect(folded.open).toBe(false);
    const reference = latestRules(PID_VL).filter((x) => !x.formula_id);
    expect(folded.querySelector("summary")?.textContent).toContain(L.rules.group_reference.replace("{count}", String(reference.length)));
    expect(within(folded).queryByRole("link", { name: "제외 정전 적용 요건" })).toBeNull();
  });

  it("sends the status filter to the server and keeps it in the URL", async () => {
    const seen: (string | null)[] = [];
    server.use(
      http.get(`${MOCK_API_BASE}/v1/projects/:pid/rules`, ({ request }) => {
        const status = new URL(request.url).searchParams.get("status");
        seen.push(status);
        // A rule with a formula left for a person to look at; reference rules get no status chip.
        const all = latestRules(PID_VL).map((x) => (x.formula_id ? { ...x, status: "needs_human" as const, approvals: [] } : x));
        const items = status === null ? all : [];
        return HttpResponse.json({ items, total: items.length });
      }),
    );
    render(wrap(<RulesScreen pid={PID_VL} />));
    await waitFor(() => expect(seen).toContain(null));
    fireEvent.click(await screen.findByRole("button", { name: new RegExp(`^${L.rule_status.needs_human}`) }));
    await waitFor(() => expect(seen).toContain("needs_human"));
    expect(currentQuery()).toBe("status=needs_human");
    expect(await screen.findByText(L.rules.filtered_empty)).toBeTruthy();
  });

  it("points to the documents tab when no rules were extracted yet", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/projects/:pid/rules`, () => HttpResponse.json({ items: [], total: 0 })));
    render(wrap(<RulesScreen pid={PID_VL} />));
    expect(await screen.findByText(L.rules.none_extracted)).toBeTruthy();
    expect(screen.getByRole("link", { name: /문서 탭에서 추출/ }).getAttribute("href")).toBe(`/projects/${PID_VL}/documents`);
  });

  it("switches to the mappings sub-tab and shows the three statuses with the mock badge", async () => {
    render(wrap(<RulesScreen pid={PID_VL} />));
    fireEvent.click(screen.getByRole("button", { name: L.rules.subtab_mappings }));
    expect(await screen.findByText("VL_모델 Inputs!B2")).toBeTruthy();
    expect(currentQuery()).toBe("tab=mappings");
    expect(screen.getByText("모델 가정 위치입니다.")).toBeTruthy();
    expect(screen.getByText(L.mapping_status.approved)).toBeTruthy();
    expect(screen.getByText(L.mapping_status.run_approved)).toBeTruthy();
    expect(screen.getAllByText(L.flag.pending_approval).length).toBe(1);
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
  });

  it("heads the mapping list with the consistency check: the excel value next to the contract value and a chip per row", async () => {
    render(wrap(<RulesScreen pid={PID_VL} />));
    fireEvent.click(screen.getByRole("button", { name: L.rules.subtab_mappings }));
    const box = await screen.findByTestId("mapping-consistency");
    expect(within(box).getByText(L.mappings.consistency_title)).toBeTruthy();
    expect(box.textContent).toContain("2칸 중 1칸 다름");
    const rows = within(box).getAllByRole("row");
    // Header plus the two mappings that carry a stored consistency result.
    expect(rows).toHaveLength(3);
    expect(rows[1]!.textContent).toContain("가용률");
    // Both values are percentages from the compare step, written like "87%".
    expect(rows[1]!.textContent).toContain("89%");
    expect(rows[1]!.textContent).toContain("87%");
    expect(within(rows[1]!).getByText(L.finding_consistency.mismatch)).toBeTruthy();
    expect(within(rows[2]!).getByText(L.finding_consistency.match)).toBeTruthy();
  });

  it("shows a date-valued mapping without a unit word after the date", async () => {
    const base = await (await fetch(`${MOCK_API_BASE}/v1/projects/${PID_VL}/mappings`)).json();
    const first = base.items[0];
    server.use(
      http.get(`${MOCK_API_BASE}/v1/projects/:pid/mappings`, () =>
        HttpResponse.json({ ...base, items: [{ ...first, value: "2019-06-30", unit: "date", consistency: null, consistency_run_id: null }], total: 1 }),
      ),
    );
    render(wrap(<RulesScreen pid={PID_VL} />));
    fireEvent.click(screen.getByRole("button", { name: L.rules.subtab_mappings }));
    const cell = await screen.findByText("2019-06-30");
    expect(cell.textContent).toBe("2019-06-30");
    expect(document.body.textContent).not.toContain("2019-06-30 date");
  });

});

describe("rule detail", () => {
  function open(rvid: string) {
    render(wrap(<RuleDetailScreen pid={PID_VL} rvid={rvid} />));
  }

  it("reused: reuse label, note, approval record and mock badge", async () => {
    open(RID_REUSED);
    expect(await screen.findByText(L.rules.reused_note)).toBeTruthy();
    expect(screen.getAllByText(L.rule_status.reused).length).toBeGreaterThan(0);
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
    const approvals = screen.getByRole("region", { name: L.rules.approvals_title });
    expect(within(approvals).getByText(new RegExp(L.approval_scope.long_term))).toBeTruthy();
    expect(screen.getByText(/minimum availability/, { selector: "blockquote" })).toBeTruthy();
    expect(screen.getByText(L.rules.approve_elsewhere)).toBeTruthy();
    expect(screen.getByText(L.formula_name["vl.margin_to_min"])).toBeTruthy();
    expect(screen.queryByText("vl.margin_to_min")).toBeNull();
  });

  it("pending_approval: pending badge and a link to the previous version", async () => {
    open(RID_PENDING);
    expect(await screen.findByText(L.rules.pending_note)).toBeTruthy();
    expect(screen.getAllByText(L.flag.pending_approval).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: RID_REVISED.slice(0, 8) }).getAttribute("href")).toBe(`/projects/${PID_VL}/rules/${RID_REVISED}`);
  });

  it("needs_human: human-check badge and both interpretations", async () => {
    open(RID_NEEDS_HUMAN);
    expect(await screen.findByText(L.rules.needs_human_note)).toBeTruthy();
    expect(screen.getAllByText(L.flag.human_check).length).toBeGreaterThan(0);
    const panel = screen.getByRole("region", { name: L.rules.interpretations_title });
    expect(within(panel).getByText("해석 1")).toBeTruthy();
    expect(within(panel).getByText("해석 2")).toBeTruthy();
    expect(within(panel).getAllByRole("listitem").length).toBe(2);
  });

  it("run_approved: this-run-only note without a mock badge", async () => {
    open(RID_RUN_APPROVED);
    expect(await screen.findByText(L.rules.run_approved_note)).toBeTruthy();
    expect(screen.getAllByText(L.rule_status.run_approved).length).toBeGreaterThan(0);
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
  });

  it("human_revised: label and the revoked reason of the earlier approval", async () => {
    open(RID_REVISED);
    expect(await screen.findByText(new RegExp("사유: 기준일 재확인"))).toBeTruthy();
    expect(screen.getAllByText(L.rule_status.human_revised).length).toBeGreaterThan(0);
    expect(screen.getByText(L.rules.no_supersedes)).toBeTruthy();
  });

  it("evidence: switches the three views, tags machine translation, summarises model cells", async () => {
    open(RID_REUSED);
    expect(await screen.findByText(/Clause 4.2/, { selector: "p" })).toBeTruthy();
    // default is the side-by-side view with both texts
    expect(screen.getByText(/조건 A에서/)).toBeTruthy();
    expect(screen.getAllByText(`[${L.clause_view.machine_translation}]`).length).toBeGreaterThanOrEqual(2);
    fireEvent.click(screen.getByRole("button", { name: L.clause_view.view_source }));
    expect(currentQuery()).toBe("view=source");
    expect(screen.queryByText(/조건 A에서/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: L.clause_view.view_ko }));
    expect(screen.getByText(/조건 A에서/)).toBeTruthy();
    expect(screen.getAllByText(`[${L.clause_view.machine_translation}]`).length).toBeGreaterThanOrEqual(1);
  });

  it("evidence: opens the page image with the evidence box when redistributable", async () => {
    open(RID_REUSED);
    fireEvent.click(await screen.findByRole("button", { name: "1쪽 그림" }));
    expect(await screen.findByAltText("1쪽 그림")).toBeTruthy();
    expect(screen.getAllByTestId("bbox").length).toBe(1);
  });

  it("evidence: a non-redistributable clause shows only its source link, no notice and no page image button", async () => {
    open(RID_PENDING);
    expect(await screen.findByRole("link", { name: L.documents.source_link })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /쪽 그림/ })).toBeNull();
    expect(screen.queryByText(new RegExp(L.clause_view.not_redistributable.slice(0, 12)))).toBeNull();
  });

  it("shows the ApiError message when the rule is missing", async () => {
    open("a0000000-0000-4000-8000-0000000000ff");
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_status["404"]);
  });
});
