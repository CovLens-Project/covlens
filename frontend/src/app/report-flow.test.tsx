import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS, errorBody } from "../mocks/handlers";
import { server } from "../mocks/server";
import { RID_R1, RID_R2 } from "../mocks/findings";
import { currentPath, resetNavigation } from "../mocks/navigation";
import { PUB_AT1, PUB_AT2, PUB_VL1, publicationOf } from "../mocks/reports";
import { checkAll, checklistOf, decisionsOf, draftVersionsOf, publishOf, putDraft } from "../mocks/review";
import { peekRun, resetRuns, setRunStatus } from "../mocks/runs";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { AuditScreen } from "./(app)/runs/[rid]/audit/AuditScreen";
import { ReportEditScreen } from "./(app)/runs/[rid]/report/ReportEditScreen";
import { DecisionScreen } from "./(app)/runs/[rid]/review/DecisionScreen";
import { PublicationScreen } from "./(app)/publications/[pubid]/PublicationScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}
function login(role: "operator" | "reviewer") {
  setSession({ token: `mock-token-${role}`, user: MOCK_USERS[role] });
}

beforeEach(() => {
  resetRuns();
  resetNavigation(`/runs/${RID_R2}/report`);
  login("reviewer");
  checkAll(RID_R2, MOCK_USERS.reviewer.id);
  setRunStatus(RID_R2, "waiting_publish");
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

type PutBody = { sections: { key: string; sentences: { text: string; evidence_ids: string[] }[] }[] };

// Records the PUT body and still answers like the mock so the screen sees a real response shape.
function capturePut() {
  const sent: { body?: PutBody } = {};
  server.use(
    http.put(`${MOCK_API_BASE}/v1/runs/:rid/report-draft`, async ({ request }) => {
      const body = (await request.json()) as PutBody;
      sent.body = body;
      return HttpResponse.json(putDraft(peekRun(RID_R2)!, body, MOCK_USERS.reviewer.id));
    }),
  );
  return sent;
}

const saveBtn = () => screen.getByRole("button", { name: L.report_edit.save }) as HTMLButtonElement;
const sentenceBox = async (section: string, n = 1) => (await screen.findByRole("textbox", { name: `${section} ${L.report_edit.sentence.replace("{n}", String(n))}` })) as HTMLTextAreaElement;

describe("draft edit (screen 36)", () => {
  it("sends sections with sentences and evidence ids, adding a sentence and a human paragraph", async () => {
    const sent = capturePut();
    render(wrap(<ReportEditScreen rid={RID_R2} />));
    const first = await sentenceBox("요약");
    expect(saveBtn().disabled).toBe(true);
    fireEvent.change(first, { target: { value: "요약을 고쳤습니다." } });
    fireEvent.click(screen.getAllByRole("button", { name: L.report_edit.add_sentence })[0]!);
    fireEvent.change(await sentenceBox("요약", 2), { target: { value: "추가한 문장" } });
    fireEvent.change(screen.getByLabelText(`요약 ${L.report_edit.sentence.replace("{n}", "2")} ${L.report_edit.evidence_add}`), { target: { value: "calc:summary" } });
    fireEvent.click(screen.getByRole("button", { name: L.report_edit.add_paragraph }));
    const human = await screen.findAllByRole("textbox", { name: new RegExp(L.report_edit.human_title) });
    fireEvent.change(human[0]!, { target: { value: "담당자 의견" } });
    fireEvent.click(saveBtn());
    await waitFor(() => expect(sent.body).toBeDefined());
    const sections = sent.body!.sections;
    expect(sections[0]).toEqual({
      key: "summary",
      sentences: [
        { text: "요약을 고쳤습니다.", evidence_ids: ["calc:summary"] },
        { text: "추가한 문장", evidence_ids: ["calc:summary"] },
      ],
    });
    // The person's paragraph goes out keyed by its position; the server keeps it as a human paragraph.
    expect(sections[sections.length - 1]).toEqual({ key: `p${sections.length - 1}`, sentences: [{ text: "담당자 의견", evidence_ids: [] }] });
    expect(await screen.findByText(L.report_edit.saved.replace("{n}", "2"))).toBeTruthy();
  });

  it("shows each problem next to its sentence with the label and the detail, never the English message", async () => {
    render(wrap(<ReportEditScreen rid={RID_R2} />));
    fireEvent.change(await sentenceBox("요약"), { target: { value: "이것은 계약 위반이다 99.9" } });
    fireEvent.click(screen.getAllByRole("button", { name: L.report_edit.add_sentence })[0]!);
    fireEvent.change(await sentenceBox("요약", 2), { target: { value: "근거 없는 문장" } });
    fireEvent.click(saveBtn());
    const list = await screen.findAllByRole("list", { name: `요약 ${L.report_edit.sentence.replace("{n}", "1")}` });
    const first = list[0]!;
    expect(within(first).getByText(L.draft_issue.forbidden_phrase)).toBeTruthy();
    expect(within(first).getByText("계약 위반이다")).toBeTruthy();
    expect(within(first).getByText(L.draft_issue.number_mismatch)).toBeTruthy();
    expect(within(first).getByText("99.9")).toBeTruthy();
    const second = (await screen.findAllByRole("list", { name: `요약 ${L.report_edit.sentence.replace("{n}", "2")}` }))[0]!;
    expect(within(second).getByText(L.draft_issue.missing_evidence)).toBeTruthy();
    expect(screen.queryByText(/validation missing_evidence/)).toBeNull();
    expect(screen.getByText(L.report_edit.has_issues.replace("{count}", "3"))).toBeTruthy();
  });

  it("shows an empty paragraph as a section problem and clears the problems once the draft passes", async () => {
    render(wrap(<ReportEditScreen rid={RID_R2} />));
    fireEvent.click(await screen.findByRole("button", { name: L.report_edit.add_paragraph }));
    fireEvent.click((await screen.findAllByRole("button", { name: L.report_edit.delete_sentence })).pop()!);
    fireEvent.click(saveBtn());
    expect(await screen.findByText(L.draft_issue.paragraph_empty)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: L.report_edit.delete_paragraph }));
    fireEvent.click(saveBtn());
    expect(await screen.findByText(`✓ ${L.report_edit.passed}`)).toBeTruthy();
    expect(draftVersionsOf(RID_R2)).toHaveLength(2);
  });

  it("is read-only for an operator and when the run is not waiting to publish", async () => {
    login("operator");
    render(wrap(<ReportEditScreen rid={RID_R2} />));
    const box = await sentenceBox("요약");
    expect(box.disabled).toBe(true);
    expect(screen.getByText(L.report_edit.readonly)).toBeTruthy();
    cleanup();
    login("reviewer");
    setRunStatus(RID_R2, "published");
    render(wrap(<ReportEditScreen rid={RID_R2} />));
    expect((await sentenceBox("요약")).disabled).toBe(true);
    expect(screen.getByText(L.report_edit.not_waiting)).toBeTruthy();
  });

  it("answers a save refused with 409 in Korean", async () => {
    server.use(http.put(`${MOCK_API_BASE}/v1/runs/:rid/report-draft`, () => HttpResponse.json(errorBody("RUN_NOT_WAITING_PUBLISH", "english"), { status: 409 })));
    render(wrap(<ReportEditScreen rid={RID_R2} />));
    fireEvent.change(await sentenceBox("요약"), { target: { value: "고침" } });
    fireEvent.click(saveBtn());
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_error.RUN_NOT_WAITING_PUBLISH);
  });
});

describe("publish (screens 45, 46)", () => {
  async function openPublish() {
    render(wrap(<DecisionScreen rid={RID_R2} />));
    return (await screen.findByRole("button", { name: L.review.publish })) as HTMLButtonElement;
  }

  it("blocks the publish button while the saved draft has problems and lists them", async () => {
    putDraft(peekRun(RID_R2)!, { sections: [{ key: "summary", sentences: [{ text: "근거 없음", evidence_ids: [] }] }] }, MOCK_USERS.reviewer.id);
    const publish = await openPublish();
    const alert = await screen.findByText(L.review.publish_issues_title.replace("{count}", "1"));
    expect(alert).toBeTruthy();
    expect(screen.getByText(new RegExp(L.draft_issue.missing_evidence))).toBeTruthy();
    expect(screen.getByRole("link", { name: L.review.go_edit }).getAttribute("href")).toBe(`/runs/${RID_R2}/report`);
    expect(publish.disabled).toBe(true);
  });

  it("shows the 409 DRAFT_HAS_ISSUES list from details beside the sentences", async () => {
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:publish`, () =>
        HttpResponse.json(
          { error: { code: "DRAFT_HAS_ISSUES", message: "english", details: { issues: [{ section_key: "summary", sentence_index: 0, code: "number_mismatch", message: "english", detail: "87.5" }] } } },
          { status: 409 },
        ),
      ),
    );
    const publish = await openPublish();
    await waitFor(() => expect(publish.disabled).toBe(false));
    fireEvent.click(publish);
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.publish }));
    expect(await screen.findByText(new RegExp(L.draft_issue.number_mismatch))).toBeTruthy();
    expect(screen.getByText("87.5")).toBeTruthy();
    expect(screen.queryByText("english")).toBeNull();
    expect(publish.disabled).toBe(true);
  });

  it("explains 409 RUN_NOT_WAITING_PUBLISH", async () => {
    server.use(http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:publish`, () => HttpResponse.json(errorBody("RUN_NOT_WAITING_PUBLISH", "english"), { status: 409 })));
    const publish = await openPublish();
    await waitFor(() => expect(publish.disabled).toBe(false));
    fireEvent.click(publish);
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.publish }));
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_error.RUN_NOT_WAITING_PUBLISH);
  });

  it("goes to the progress screen after the 202 queued answer", async () => {
    const publish = await openPublish();
    await waitFor(() => expect(publish.disabled).toBe(false));
    fireEvent.click(publish);
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.publish }));
    await waitFor(() => expect(publishOf(RID_R2)).toBeDefined());
    await waitFor(() => expect(currentPath()).toBe(`/runs/${RID_R2}/progress`));
  });
});

describe("publication (screen 47)", () => {
  it("leaves no empty piece in the header when the period label is missing", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/publications/:pubid`, () => HttpResponse.json({ ...publicationOf(PUB_AT2)!, period_label: null })));
    render(wrap(<PublicationScreen pubid={PUB_AT2} />));
    const meta = (await screen.findByText(/담당자 승인/)).textContent ?? "";
    expect(meta).not.toMatch(/·\s*·/);
    expect(meta.startsWith("·")).toBe(false);
  });

  it("heads the issued report with its start ~ end when the period has no label", async () => {
    const base = publicationOf(PUB_AT2)!;
    server.use(http.get(`${MOCK_API_BASE}/v1/publications/:pubid`, () => HttpResponse.json({ ...base, period_label: null, period_start: "2030-04-01", period_end: "2030-06-30" })));
    render(wrap(<PublicationScreen pubid={PUB_AT2} />));
    // Once in the page header line and once in the document head.
    expect(await screen.findAllByText(/2030-04-01 ~ 2030-06-30/, { selector: "p" })).toHaveLength(2);
  });

  it("shows the verdict table, cause report, watchlist, questionnaire, comment and the previous version link", async () => {
    render(wrap(<PublicationScreen pubid={PUB_AT2} />));
    expect(await screen.findByText(L.publication.verdict_table)).toBeTruthy();
    const table = screen.getByRole("table");
    expect(within(table).getByText("가용률")).toBeTruthy();
    expect(table.querySelector('[data-verdict="suspected_breach"]')).not.toBeNull();
    // Table rows carry their flags (frontend/CLAUDE.md): pending approval and human check are never dropped.
    expect(within(table).getByText(L.flag.pending_approval)).toBeTruthy();
    expect(within(table).getByText(L.flag.human_check)).toBeTruthy();
    expect(screen.getByText("약정 점검 결과")).toBeTruthy();
    expect(screen.getByText(L.publication.watchlist)).toBeTruthy();
    expect(screen.getByText(/가용률이 기준에 근접합니다/)).toBeTruthy();
    // A proposal now names its item and carries the verdict of its finding.
    const watch = document.querySelector('[data-part="watchlist"]') as HTMLElement;
    expect(within(watch).getByText("누적 정전")).toBeTruthy();
    expect(watch.querySelectorAll("[data-verdict]")).toHaveLength(3);
    // Stored code strings show as labels (I-49).
    expect(screen.getByText(`${L.verdict.caution}: ${L.reason_code.MARGIN_BELOW_THRESHOLD} · ${L.reason_code.INTERPRETATION_UNRESOLVED}`)).toBeTruthy();
    expect(screen.getByText(`${L.verdict.undeterminable}: ${L.reason_code.NO_EVIDENCE}`)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/MARGIN_BELOW_THRESHOLD|INTERPRETATION_UNRESOLVED/);
    expect(screen.getByText("정전 기록의 제외 사유를 확인할 수 있는 자료가 있습니까?")).toBeTruthy();
    expect(screen.getByText("근거 확인함")).toBeTruthy();
    expect(screen.getByRole("link", { name: L.publication.prev_version.replace("{version}", "1") }).getAttribute("href")).toBe(`/publications/${PUB_AT1}`);
    expect(screen.getByRole("link", { name: L.publication.audit_link }).getAttribute("href")).toBe(`/runs/90000000-0000-4000-8000-0000000000e2/audit`);
  });

  it("shows none for parts the publication does not have", async () => {
    server.use(
      http.get(`${MOCK_API_BASE}/v1/publications/:pubid`, () =>
        HttpResponse.json({ id: PUB_VL1, run_id: RID_R1, version: 1, published_by: "x", published_at: "2030-07-14T07:40:00Z", verdict_table: [], cause_report: [], watchlist: [], questionnaire: [], review_comment: null }),
      ),
    );
    render(wrap(<PublicationScreen pubid={PUB_VL1} />));
    await screen.findByText(L.publication.questionnaire);
    expect(screen.getAllByText(L.publication.none)).toHaveLength(4);
  });
});

describe("audit (screens 49, 50)", () => {
  it("lists events with Korean names, an unknown event as its code, pinned inputs, the model summary and neighbours", async () => {
    server.use(
      http.get(`${MOCK_API_BASE}/v1/runs/:rid/audit`, () =>
        HttpResponse.json({
          run_id: RID_R2,
          events: [
            { at: "2030-07-01T10:00:00Z", actor: "user:00000000-0000-4000-8000-000000000002", event: "review_submitted", target: RID_R2, data: {} },
            { at: "2030-07-01T10:30:00Z", actor: "user:00000000-0000-4000-8000-000000000002", event: "report_draft_edited", target: null, data: {} },
            { at: "2030-07-01T11:00:00Z", actor: "user:00000000-0000-4000-8000-000000000002", event: "publish_requested", target: null, data: {} },
            { at: "2030-07-01T11:01:00Z", actor: "agent", event: "brand_new_event", target: null, data: {} },
            { at: "2030-07-01T11:02:00Z", actor: "system:resolve_rules", event: "rule_extracted", target: null, data: {} },
          ],
          input_sets: [{ input_set_id: "00000000-0000-4000-8000-0000000000a1", previous_input_set_id: null, inputs: [{ role: "contract", title: "조건서.pdf", version_label: "v1", sha256: "ab".repeat(32), excluded: false }, { title: "옛 조건서.pdf", version_label: "v0", excluded: true }] }],
          rule_version_ids: ["60000000-0000-4000-8000-000000000001"],
          llm_calls: [{ task: "draft", model: "claude-haiku", calls: 2, input_tokens: 4200, output_tokens: 900, cost_usd: 0.0123 }],
          previous_run: { id: RID_R1, run_no: "VL-001-R1", status: "published" },
          next_run: null,
        }),
      ),
    );
    render(wrap(<AuditScreen rid={RID_R2} />));
    expect(await screen.findByText(L.audit_event.review_submitted)).toBeTruthy();
    expect(screen.getByText(L.audit_event.report_draft_edited)).toBeTruthy();
    expect(screen.getByText(L.audit_event.rule_extracted)).toBeTruthy();
    expect(screen.getByText(L.audit.actor_system)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/system:resolve_rules|rule_extracted/);
    expect(screen.getByText(L.audit_event.publish_requested)).toBeTruthy();
    expect(screen.getByText("brand_new_event")).toBeTruthy();
    expect(screen.getByText(/조건서.pdf · v1/)).toBeTruthy();
    expect(screen.getByText(new RegExp(L.audit.excluded))).toBeTruthy();
    expect(screen.getByText("claude-haiku")).toBeTruthy();
    expect(screen.getByText("4,200 · 900")).toBeTruthy();
    expect(screen.getByRole("link", { name: new RegExp("VL-001-R1") }).getAttribute("href")).toBe(`/runs/${RID_R1}/audit`);
    expect(screen.getByText(L.audit.next_none)).toBeTruthy();
  });

  it("shows what the review and the draft edit left in the mock's own events", async () => {
    putDraft(peekRun(RID_R2)!, { sections: [{ key: "summary", sentences: [{ text: "x", evidence_ids: ["calc:summary"] }] }] }, MOCK_USERS.reviewer.id);
    render(wrap(<AuditScreen rid={RID_R2} />));
    expect(await screen.findByText(L.audit_event.report_draft_edited)).toBeTruthy();
    expect(screen.getByText(L.audit_event.draft_created)).toBeTruthy();
  });
});

describe("decision payloads and errors", () => {
  beforeEach(() => {
    setRunStatus(RID_R2, "waiting_review");
  });
  const reasonBox = () => screen.getByLabelText(L.review.reason_label);
  async function openDecisions() {
    render(wrap(<DecisionScreen rid={RID_R2} />));
    await screen.findByText(L.review.requests_title);
    await waitFor(() => expect(screen.queryByText(L.review.locked)).toBeNull());
  }
  const pick = (a: keyof typeof L.decision_action) => fireEvent.click(screen.getByRole("radio", { name: new RegExp(`^${L.decision_action[a]}`) }));
  // Approve starts with every waiting request selected; keep just the one under test.
  function approveOnly(name: RegExp) {
    pick("approve");
    for (const box of screen.getAllByRole("checkbox", { name: /·/ })) if (!name.test(box.parentElement?.textContent ?? "")) fireEvent.click(box);
    expect((screen.getByRole("checkbox", { name }) as HTMLInputElement).checked).toBe(true);
  }
  async function confirm() {
    fireEvent.click(screen.getByRole("button", { name: L.review.submit }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.confirm_submit }));
  }
  function capture(out: { route: string; status: string } = { route: "approve", status: "running" }) {
    const sent: { body?: unknown } = {};
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs/:rid/decisions`, async ({ request }) => {
        sent.body = await request.json();
        return HttpResponse.json(out, { status: 202 });
      }),
    );
    return sent;
  }

  it("sends the document version id when approving a version conflict", async () => {
    await openDecisions();
    const sent = capture();
    approveOnly(/VL_조건서.pdf/);
    fireEvent.click(screen.getByRole("radio", { name: "v2" }));
    fireEvent.change(reasonBox(), { target: { value: "최신 판 사용" } });
    await confirm();
    await waitFor(() => expect(sent.body).toBeDefined());
    expect(sent.body).toEqual({ decisions: [{ request_id: expect.any(String), action: "approve", reason: "최신 판 사용", payload: { document_version_id: "40000000-0000-4000-8000-0000000000c2" } }] });
  });

  it("sends an empty payload when approving a rule and lists no missing_type target", async () => {
    await openDecisions();
    const sent = capture();
    approveOnly(/가용률 규칙/);
    fireEvent.change(reasonBox(), { target: { value: "승인" } });
    await confirm();
    await waitFor(() => expect(sent.body).toBeDefined());
    expect(sent.body).toEqual({ decisions: [{ request_id: expect.any(String), action: "approve", reason: "승인", payload: {} }] });
  });

  it("confirms a missing type: approve sends an empty payload and the dialog says it is not asked again", async () => {
    await openDecisions();
    const sent = capture();
    approveOnly(/불가항력 조항/);
    expect(screen.getByText(L.review.help_approve_missing_type)).toBeTruthy();
    expect((screen.getByRole("button", { name: L.review.submit }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(reasonBox(), { target: { value: "계약서에 불가항력 조항 없음 확인" } });
    fireEvent.click(screen.getByRole("button", { name: L.review.submit }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(L.review.confirm_missing_type_note)).toBeTruthy();
    expect(dialog.textContent).toContain(L.review.action_missing_type_confirm);
    fireEvent.click(within(dialog).getByRole("button", { name: L.review.confirm_submit }));
    await waitFor(() => expect(sent.body).toBeDefined());
    expect(sent.body).toEqual({ decisions: [{ request_id: expect.any(String), action: "approve", reason: "계약서에 불가항력 조항 없음 확인", payload: {} }] });
  });

  it("offers no missing_type target for reject or revise", async () => {
    await openDecisions();
    for (const a of ["reject", "revise"] as const) {
      pick(a);
      expect(screen.queryByRole(a === "reject" ? "checkbox" : "radio", { name: /불가항력 조항/ })).toBeNull();
    }
  });

  it("shows why a cross reference is asked: clause, written reference, suggested target, expected content", async () => {
    await openDecisions();
    const card = document.querySelector('[data-request="rule"] [data-xref="mismatch"]') as HTMLElement;
    expect(card).not.toBeNull();
    expect(card.textContent).toContain("제 12조");
    expect(card.textContent).toContain("제 14조");
    expect(card.textContent).toContain("원상복구 의무를 정한 조항");
    expect(card.textContent).toContain(L.review.xref_written);
    expect(screen.getByText(new RegExp(L.request_why.cross_reference_mismatch))).toBeTruthy();
    // a general rule request keeps the pending_approval wording and has no cross-reference block
    expect(screen.getAllByText(new RegExp(L.request_why.pending_approval)).length).toBeGreaterThan(0);
    expect(document.querySelectorAll('[data-xref="mismatch"]').length).toBe(1);
  });

  it("answers the mock's D-43 checks: missing_type accepts approve and refuses reject with 422", async () => {
    const reqs = (await (await fetch(`${MOCK_API_BASE}/v1/runs/${RID_R2}/review`, { headers: { Authorization: "Bearer mock-token-reviewer" } })).json()) as { requests: { id: string; kind: string }[] };
    const missing = reqs.requests.find((r) => r.kind === "missing_type")!;
    const post = (action: string) =>
      fetch(`${MOCK_API_BASE}/v1/runs/${RID_R2}/decisions`, {
        method: "POST",
        headers: { Authorization: "Bearer mock-token-reviewer", "Content-Type": "application/json" },
        body: JSON.stringify({ decisions: [{ request_id: missing.id, action, reason: "확인", payload: {} }] }),
      });
    const rejected = await post("reject");
    expect(rejected.status).toBe(422);
    expect(await rejected.json()).toEqual({ error: { code: "INVALID_DECISION", message: expect.any(String), details: { index: 0, reason: "action_not_allowed_for_kind" } } });
    expect((await post("approve")).status).toBe(202);
  });

  it("shows INVALID_DECISION with the index and the reason in Korean", async () => {
    await openDecisions();
    server.use(http.post(`${MOCK_API_BASE}/v1/runs/:rid/decisions`, () => HttpResponse.json({ error: { code: "INVALID_DECISION", message: "english", details: { index: 0, reason: "request_already_decided" } } }, { status: 422 })));
    pick("reject_run");
    fireEvent.change(reasonBox(), { target: { value: "반려" } });
    await confirm();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(L.review.invalid_decision.replace("{n}", "1").replace("{reason}", L.invalid_decision_reason.request_already_decided));
  });

  it("answers the mock's own D-41 checks: an interpretation needs a listed reading", async () => {
    await openDecisions();
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs/:rid/decisions`, () =>
        HttpResponse.json({ error: { code: "INVALID_DECISION", message: "x", details: { index: 1, reason: "interpretation_out_of_range" } } }, { status: 422 }),
      ),
    );
    pick("reject_run");
    fireEvent.change(reasonBox(), { target: { value: "반려" } });
    await confirm();
    expect((await screen.findByRole("alert")).textContent).toContain(L.invalid_decision_reason.interpretation_out_of_range);
  });

  it("stays on the screen with a waiting notice after a supplement, and the resume button restarts the run", async () => {
    await openDecisions();
    pick("supplement");
    fireEvent.click(screen.getByRole("checkbox", { name: L.document_role.actuals }));
    fireEvent.change(reasonBox(), { target: { value: "실적 보완" } });
    await confirm();
    await waitFor(() => expect(decisionsOf(RID_R2)).toHaveLength(1));
    expect(await screen.findByText(L.review.supplement_waiting)).toBeTruthy();
    expect(currentPath()).not.toContain("progress");
    fireEvent.click(screen.getByRole("button", { name: L.review.resume_supplement }));
    await waitFor(() => expect(currentPath()).toBe(`/runs/${RID_R2}/progress`));
    expect(peekRun(RID_R2)?.status).toBe("waiting_review");
  });

  it("shows the resume button to an operator as well, and explains 409 RUN_NOT_WAITING_SUPPLEMENT", async () => {
    login("operator");
    setRunStatus(RID_R2, "waiting_supplement");
    render(wrap(<DecisionScreen rid={RID_R2} />));
    const button = await screen.findByRole("button", { name: L.review.resume_supplement });
    server.use(http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:resume-after-supplement`, () => HttpResponse.json(errorBody("RUN_NOT_WAITING_SUPPLEMENT", "english"), { status: 409 })));
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_error.RUN_NOT_WAITING_SUPPLEMENT);
  });

  it("explains a blank checklist note refused with 422 INVALID_NOTE", async () => {
    const { ChecklistScreen } = await import("./(app)/runs/[rid]/review/ChecklistScreen");
    server.use(http.put(`${MOCK_API_BASE}/v1/runs/:rid/checklist/:fid`, () => HttpResponse.json(errorBody("INVALID_NOTE", "english"), { status: 422 })));
    checklistOf(RID_R2)[0]!.status = "unchecked";
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await screen.findByRole("article", { name: "가용률" });
    await waitFor(() => expect((within(card).getByRole("button", { name: L.review.agree_next }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(card).getByRole("button", { name: L.review.agree_next }));
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_error.INVALID_NOTE);
  });
});
