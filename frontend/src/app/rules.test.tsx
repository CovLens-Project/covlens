import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { PID_VL, RID_NEEDS_HUMAN, RID_PENDING, RID_REUSED, RID_REVISED, RID_RUN_APPROVED } from "../mocks/data";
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
  it("lists the rules with slot, condition, formula, author and the mock badge", async () => {
    render(wrap(<RulesScreen pid={PID_VL} />));
    const link = await screen.findByRole("link", { name: "MOCK-AV-01" });
    expect(link.getAttribute("href")).toBe(`/projects/${PID_VL}/rules/${RID_REUSED}`);
    const row = link.closest("tr")!;
    expect(within(row).getByText(">= 87 %")).toBeTruthy();
    expect(within(row).getByText("availability_v1")).toBeTruthy();
    expect(within(row).getByText(L.rules.author_llm)).toBeTruthy();
    expect(within(row).getByText(L.flag.mock)).toBeTruthy();
    expect(screen.getAllByText(L.flag.pending_approval).length).toBeGreaterThan(0);
    expect(screen.getAllByText(L.flag.human_check).length).toBeGreaterThan(0);
    expect(screen.getByText(L.rules.author_mock_defaults)).toBeTruthy();
  });

  it("sends the status filter to the server and keeps it in the URL", async () => {
    const seen: (string | null)[] = [];
    server.use(
      http.get(`${MOCK_API_BASE}/v1/projects/:pid/rules`, ({ request }) => {
        seen.push(new URL(request.url).searchParams.get("status"));
        return HttpResponse.json({ items: [], total: 0 });
      }),
    );
    render(wrap(<RulesScreen pid={PID_VL} />));
    await waitFor(() => expect(seen).toContain(null));
    fireEvent.click(screen.getByRole("button", { name: L.rule_status.needs_human }));
    await waitFor(() => expect(seen).toContain("needs_human"));
    expect(currentQuery()).toBe("status=needs_human");
    expect(await screen.findByText(L.rules.empty)).toBeTruthy();
  });

  it("switches to the mappings sub-tab and shows the three statuses with the mock badge", async () => {
    render(wrap(<RulesScreen pid={PID_VL} />));
    fireEvent.click(screen.getByRole("button", { name: L.rules.subtab_mappings }));
    expect(await screen.findByText("모의_VL_모델 Inputs!B2")).toBeTruthy();
    expect(currentQuery()).toBe("tab=mappings");
    expect(screen.getByText("모의 데이터의 모델 가정 위치입니다.")).toBeTruthy();
    expect(screen.getByText(L.mapping_status.approved)).toBeTruthy();
    expect(screen.getByText(L.mapping_status.run_approved)).toBeTruthy();
    expect(screen.getAllByText(L.flag.pending_approval).length).toBe(1);
    expect(screen.getAllByText(L.flag.mock).length).toBe(3);
  });

  it("shows the not-ready state for the alert policy sub-tab", async () => {
    resetNavigation(`/projects/${PID_VL}/rules?tab=alert_policy`);
    render(wrap(<RulesScreen pid={PID_VL} />));
    expect(await screen.findByText(L.rules.alert_policy_soon)).toBeTruthy();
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
    expect(screen.getAllByText(L.flag.mock).length).toBeGreaterThan(0);
    const approvals = screen.getByRole("region", { name: L.rules.approvals_title });
    expect(within(approvals).getByText(new RegExp(L.approval_scope.long_term))).toBeTruthy();
    expect(screen.getByText(/Minimum availability/, { selector: "blockquote" })).toBeTruthy();
    expect(screen.getByText(L.rules.approve_elsewhere)).toBeTruthy();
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
    expect(within(panel).getByText("해석 1 (모의)")).toBeTruthy();
    expect(within(panel).getByText("해석 2 (모의)")).toBeTruthy();
    expect(within(panel).getAllByRole("listitem").length).toBe(2);
  });

  it("run_approved: this-run-only note with the mock badge and the run scope", async () => {
    open(RID_RUN_APPROVED);
    expect(await screen.findByText(L.rules.run_approved_note)).toBeTruthy();
    expect(screen.getAllByText(L.rule_status.run_approved).length).toBeGreaterThan(0);
    expect(screen.getAllByText(L.flag.mock).length).toBeGreaterThan(0);
    expect(within(screen.getByRole("region", { name: L.rules.approvals_title })).getByText(new RegExp(L.approval_scope.run))).toBeTruthy();
  });

  it("human_revised: label and the revoked reason of the earlier approval", async () => {
    open(RID_REVISED);
    expect(await screen.findByText(new RegExp("모의 사유: 기준일 재확인"))).toBeTruthy();
    expect(screen.getAllByText(L.rule_status.human_revised).length).toBeGreaterThan(0);
    expect(screen.getByText(L.rules.no_supersedes)).toBeTruthy();
  });

  it("evidence: switches the three views, tags machine translation, summarises model cells", async () => {
    open(RID_REUSED);
    expect(await screen.findByText(/Mock clause A/, { selector: "p" })).toBeTruthy();
    // default is the side-by-side view with both texts
    expect(screen.getByText(/시연 조건 A에서/)).toBeTruthy();
    expect(screen.getAllByText(`[${L.clause_view.machine_translation}]`).length).toBeGreaterThanOrEqual(2);
    fireEvent.click(screen.getByRole("button", { name: L.clause_view.view_source }));
    expect(currentQuery()).toBe("view=source");
    expect(screen.queryByText(/시연 조건 A에서/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: L.clause_view.view_ko }));
    expect(screen.getByText(/시연 조건 A에서/)).toBeTruthy();
    expect(screen.getAllByText(`[${L.clause_view.machine_translation}]`).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("모델 칸 · 모의_VL_모델 Inputs!B2 = 89")).toBeTruthy();
  });

  it("evidence: opens the page image with the evidence box when redistributable", async () => {
    open(RID_REUSED);
    fireEvent.click(await screen.findByRole("button", { name: "1쪽 그림" }));
    expect(await screen.findByAltText("1쪽 그림")).toBeTruthy();
    expect(screen.getAllByTestId("bbox").length).toBe(1);
  });

  it("evidence: a non-redistributable clause shows the notice and no page image button", async () => {
    open(RID_PENDING);
    expect(await screen.findByText(new RegExp(L.clause_view.not_redistributable.slice(0, 12)))).toBeTruthy();
    expect(screen.queryByRole("button", { name: /쪽 그림/ })).toBeNull();
    expect(screen.getByRole("link", { name: L.documents.source_link })).toBeTruthy();
    expect(screen.getByText(/문서 · 모의_VL_누락증빙\.pdf/)).toBeTruthy();
  });

  it("shows the ApiError message when the rule is missing", async () => {
    open("a0000000-0000-4000-8000-0000000000ff");
    expect((await screen.findByRole("alert")).textContent).toBe("not found");
  });
});
