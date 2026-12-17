import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS, errorBody } from "../mocks/handlers";
import { server } from "../mocks/server";
import { PID_VL } from "../mocks/data";
import { RID_R2 } from "../mocks/findings";
import { currentPath, currentQuery, resetNavigation } from "../mocks/navigation";
import { checkAll, checklistOf, decisionsOf, publishOf, requestsOf } from "../mocks/review";
import { resetRuns, setRunStatus } from "../mocks/runs";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { ChecklistScreen } from "./(app)/runs/[rid]/review/ChecklistScreen";
import { DecisionScreen } from "./(app)/runs/[rid]/review/DecisionScreen";
import { ProgressScreen } from "./(app)/runs/[rid]/progress/ProgressScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));
vi.mock("../lib/polling", () => ({ POLL_INTERVAL_MS: 20 }));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

function login(role: "operator" | "reviewer") {
  setSession({ token: `mock-token-${role}`, user: MOCK_USERS[role] });
}

beforeEach(() => {
  resetRuns();
  resetNavigation(`/runs/${RID_R2}/review`);
  login("reviewer");
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

// One card is open at a time; the row of check boxes picks it.
async function openCard(title: string) {
  const picker = await screen.findByRole("group", { name: L.review.pick_item });
  fireEvent.click(within(picker).getByRole("button", { name: new RegExp(title) }));
  return await screen.findByRole("article", { name: title });
}

describe("checklist", () => {
  it("opens the first unchecked card with its marks, and switches cards from the check boxes", async () => {
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await screen.findByRole("article", { name: "가용률" });
    await waitFor(() => expect(card.querySelector('[data-flag="pending_approval"]')).not.toBeNull());
    expect(card.querySelector('[data-flag="provisional"]')).not.toBeNull();
    expect(within(card).getByText(L.review.result_title)).toBeTruthy();
    expect(within(card).getByText(L.review.b_contract)).toBeTruthy();
    const outage = await openCard("제외 정전 승인");
    await waitFor(() => expect(outage.querySelector('[data-flag="human_check"]')).not.toBeNull());
    expect(currentQuery()).toContain("item=");
    // The step bar carries the progress.
    expect(screen.getByText("확인 0/4")).toBeTruthy();
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
  });

  it("shows the grey hold strip under the run steps with the counts to clear and a button to the first item", async () => {
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const strip = (await screen.findByText(L.run_progress.hold_title)).closest("div") as HTMLElement;
    await waitFor(() => expect(strip.textContent).toContain("확인할 항목이 4건"));
    expect(strip.textContent).toContain(`${requestsOf(RID_R2).length}건`);
    expect(within(strip).getByRole("link", { name: new RegExp(L.run_progress.hold_open) }).getAttribute("href")).toBe(`/runs/${RID_R2}/review`);
    // Steps 1 and 2 are done as soon as the run has stopped.
    expect(document.querySelector('[data-step="findings"]')?.className).toMatch(/done/);
  });

  it("takes the hold strip counts from the run's own tally when the run carries one", async () => {
    const base = await (await fetch(`${MOCK_API_BASE}/v1/runs/${RID_R2}`, { headers: { authorization: "Bearer t" } })).json();
    server.use(
      http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () =>
        HttpResponse.json({ ...base, review_tally: { decisions: 5, checklist: 9, checklist_unchecked: 0 } }),
      ),
    );
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const strip = (await screen.findByText(L.run_progress.hold_title)).closest("div") as HTMLElement;
    await waitFor(() => expect(strip.textContent).toContain("5건"));
    // Nothing left to check, so the line speaks of the decisions only and the button goes to them.
    expect(strip.textContent).toContain(L.run_progress.hold_decide_note.replace("{decide}", "5"));
    expect(strip.textContent).not.toContain("확인할 항목이 0건");
    expect(within(strip).getByRole("link", { name: new RegExp(L.run_progress.hold_decide_open) }).getAttribute("href")).toBe(`/runs/${RID_R2}/review/decide`);
  });

  it("says the review is over when nothing is left to check or decide", async () => {
    const base = await (await fetch(`${MOCK_API_BASE}/v1/runs/${RID_R2}`, { headers: { authorization: "Bearer t" } })).json();
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () => HttpResponse.json({ ...base, review_tally: { decisions: 0, checklist: 9, checklist_unchecked: 0 } })));
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const strip = (await screen.findByText(L.run_progress.review_done_title)).closest("div") as HTMLElement;
    expect(strip.textContent).toContain(L.run_progress.review_done_note);
    expect(strip.textContent).not.toContain("끝나야 발행할 수 있습니다");
    expect(within(strip).getByRole("link", { name: new RegExp(L.run_progress.review_done_open) }).getAttribute("href")).toBe(`/runs/${RID_R2}/review/decide`);
  });

  it("shows dates and the delay in days on a COD card, with no zero base and no English unit", async () => {
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await openCard("상업운전개시일");
    await waitFor(() => expect(card.textContent).toContain("2019-06-30"));
    const value = (label: string) => [...card.querySelectorAll("dl div")].find((d) => d.querySelector("dt")?.textContent === label)?.querySelector("dd")?.textContent;
    expect(value(L.review.base_value)).toBe("2019-06-30");
    expect(value(L.review.actual_value)).toBe("2019-11-29");
    expect(value(L.review.deviation)).toBe("152일");
    expect(card.textContent).not.toMatch(/\bdays\b|\bhours\b|\bmonths\b|-152|152 일/);
  });

  it("writes the residual share as a percentage in the hypotheses basis", async () => {
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await openCard("원인 분석: 원인 미확정");
    await waitFor(() => expect(card.textContent).toContain(L.review.b_residual.replace("{value}", "40%")));
  });

  it("links to the whole findings table", async () => {
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    await screen.findByRole("article", { name: "가용률" });
    const link = await screen.findByRole("link", { name: /판정표 전체 보기/ });
    expect(link.getAttribute("href")).toBe(`/runs/${RID_R2}/findings`);
  });

  it("reads the run again after a check, so the hold line above the steps follows", async () => {
    let runReads = 0;
    server.events.on("request:start", ({ request }) => {
      if (request.method === "GET" && new URL(request.url).pathname.endsWith(`/v1/runs/${RID_R2}`)) runReads += 1;
    });
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await screen.findByRole("article", { name: "가용률" });
    await waitFor(() => expect(runReads).toBeGreaterThan(0));
    const before = runReads;
    await waitFor(() => expect((within(card).getByRole("button", { name: L.review.agree_next }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(card).getByRole("button", { name: L.review.agree_next }));
    await screen.findByText("확인 1/4");
    await waitFor(() => expect(runReads).toBeGreaterThan(before));
    server.events.removeAllListeners();
  });

  it("blocks a disagreement with an empty memo and sends it once filled", async () => {
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await screen.findByRole("article", { name: "가용률" });
    await waitFor(() => expect((within(card).getByRole("button", { name: L.review.disagree }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(card).getByRole("button", { name: L.review.disagree }));
    const submit = within(card).getByRole("button", { name: L.review.disagree_submit }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    expect(within(card).getByText(L.review.memo_required)).toBeTruthy();
    fireEvent.change(within(card).getByRole("textbox"), { target: { value: "   " } });
    expect(submit.disabled).toBe(true);
    let body: unknown;
    server.use(
      http.put(`${MOCK_API_BASE}/v1/runs/:rid/checklist/:fid`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...checklistOf(RID_R2)[0]!, status: "disagreed", note: "모의 이견" });
      }),
    );
    fireEvent.change(within(card).getByRole("textbox"), { target: { value: "모의 이견" } });
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await waitFor(() => expect(body).toEqual({ status: "disagreed", note: "모의 이견" }));
  });

  it("agrees with a note the contract accepts, counts progress and moves to the next card", async () => {
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await screen.findByRole("article", { name: "가용률" });
    await waitFor(() => expect((within(card).getByRole("button", { name: L.review.agree_next }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(card).getByRole("button", { name: L.review.agree_next }));
    await screen.findByText("확인 1/4");
    expect(checklistOf(RID_R2).find((i) => i.item_key === "availability")?.note).toBe(L.review.agreed_default_note);
    expect(await screen.findByRole("article", { name: "제외 정전 승인" })).toBeTruthy();
    const picker = screen.getByRole("group", { name: L.review.pick_item });
    expect(within(picker).getByRole("button", { name: new RegExp(`가용률 · ${L.review.item_checked}`) })).toBeTruthy();
  });

  it("lets an operator read but not act", async () => {
    login("operator");
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await screen.findByRole("article", { name: "가용률" });
    expect((within(card).getByRole("button", { name: L.review.agree_next }) as HTMLButtonElement).disabled).toBe(true);
    expect((within(card).getByRole("button", { name: L.review.disagree }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(L.review.reviewer_only)).toBeTruthy();
  });

  it("opens review and publish only after everything is checked", async () => {
    const view = render(wrap(<ChecklistScreen rid={RID_R2} />));
    await screen.findByRole("article", { name: "가용률" });
    expect(screen.queryByRole("link", { name: L.review.go_publish })).toBeNull();
    view.unmount();
    checkAll(RID_R2, MOCK_USERS.reviewer.id);
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const link = await screen.findByRole("link", { name: L.review.go_publish });
    expect(link.getAttribute("href")).toBe(`/runs/${RID_R2}/review/decide`);
  });

  it("keeps the buttons off and offers a retry while the finding detail cannot be loaded", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json(errorBody("INTERNAL", "x"), { status: 500 })));
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await screen.findByRole("article", { name: "가용률" });
    expect((await within(card).findByRole("alert")).textContent).toContain(L.review.detail_error);
    expect((within(card).getByRole("button", { name: L.review.agree_next }) as HTMLButtonElement).disabled).toBe(true);
    expect((within(card).getByRole("button", { name: L.review.disagree }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(card).getByRole("button", { name: L.review.detail_retry })).toBeTruthy();
  });

  it("shows the code's Korean line when the run changed under the reviewer (409)", async () => {
    server.use(http.put(`${MOCK_API_BASE}/v1/runs/:rid/checklist/:fid`, () => HttpResponse.json(errorBody("RUN_NOT_WAITING_REVIEW", "x"), { status: 409 })));
    render(wrap(<ChecklistScreen rid={RID_R2} />));
    const card = await screen.findByRole("article", { name: "가용률" });
    await waitFor(() => expect((within(card).getByRole("button", { name: L.review.agree_next }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(card).getByRole("button", { name: L.review.agree_next }));
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_error.RUN_NOT_WAITING_REVIEW);
  });
});

async function openDecisions() {
  checkAll(RID_R2, MOCK_USERS.reviewer.id);
  render(wrap(<DecisionScreen rid={RID_R2} />));
  await screen.findByText(L.review.requests_title);
  await waitFor(() => expect(screen.queryByText(L.review.locked)).toBeNull());
}

const submitBtn = () => screen.getByRole("button", { name: L.review.submit }) as HTMLButtonElement;
const reasonBox = () => screen.getByLabelText(L.review.reason_label);
const pickAction = (a: keyof typeof L.decision_action) => fireEvent.click(screen.getByRole("radio", { name: new RegExp(`^${L.decision_action[a]}`) }));

function captureDecisions() {
  const sent: { body: unknown } = { body: undefined };
  server.use(
    http.post(`${MOCK_API_BASE}/v1/runs/:rid/decisions`, async ({ request }) => {
      sent.body = await request.json();
      return HttpResponse.json({ route: "approve", status: "running" }, { status: 202 });
    }),
  );
  return sent;
}

describe("decisions", () => {
  it("shows requests with the mock mark and blocks every action until a reason is written", async () => {
    await openDecisions();
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
    expect(screen.getByText(/가용률 규칙/, { selector: "strong" })).toBeTruthy();
    for (const a of ["approve", "revise", "reject", "supplement", "reject_run"] as const) {
      pickAction(a);
      if (a === "approve") {
        fireEvent.click(screen.getByRole("radio", { name: /해석 B/ }));
        fireEvent.click(screen.getByRole("radio", { name: "v1" }));
      }
      if (a === "revise" || a === "reject") fireEvent.click(screen.getAllByRole(a === "reject" ? "checkbox" : "radio", { name: /가용률 규칙/ })[0]!);
      if (a === "revise") fireEvent.change(screen.getByLabelText(L.review.f_metric), { target: { value: "availability" } });
      if (a === "supplement") fireEvent.click(screen.getByRole("checkbox", { name: L.document_role.actuals }));
      expect(submitBtn().disabled).toBe(true);
      expect(screen.getByText(L.review.reason_required)).toBeTruthy();
      fireEvent.change(reasonBox(), { target: { value: "  " } });
      expect(submitBtn().disabled).toBe(true);
      fireEvent.change(reasonBox(), { target: { value: "" } });
    }
  });

  it("shows the Korean line for a why code, also with a validation detail, and keeps a free note as written", async () => {
    server.use(
      http.get(`${MOCK_API_BASE}/v1/runs/:rid/review`, () => {
        const [first, second, third] = requestsOf(RID_R2);
        const requests = [
          { ...first!, why: "needs_human" },
          { ...second!, why: "validation_failed: value_not_in_clause" },
          { ...third!, why: "조항이 두 가지로 읽힙니다." },
        ];
        return HttpResponse.json({ locked: false, requests });
      }),
    );
    await openDecisions();
    const whyLine = (text: string) => screen.getByText((_, el) => el?.tagName === "P" && el.textContent === `${L.review.request_why}: ${text}`);
    expect(whyLine(L.request_why.needs_human)).toBeTruthy();
    expect(whyLine(L.request_why.validation_failed)).toBeTruthy();
    expect(whyLine("조항이 두 가지로 읽힙니다.")).toBeTruthy();
    expect(screen.queryByText(/value_not_in_clause/)).toBeNull();
  });

  it("selects every waiting request for approve and sends them in one POST with each chosen option", async () => {
    await openDecisions();
    const sent = captureDecisions();
    pickAction("approve");
    for (const name of [/가용률 규칙/, /모델 매핑/, /상업운전개시일 해석/, /VL_조건서/, /원상복구 규칙/, /불가항력 조항/]) expect((screen.getByRole("checkbox", { name }) as HTMLInputElement).checked).toBe(true);
    expect(screen.queryByText(/승인되지 않은 채 발행 단계로/)).toBeNull();
    expect(screen.getByText(L.review.option_required)).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: /해석 B/ }));
    expect(screen.getByText(L.review.option_required)).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "v1" }));
    fireEvent.change(reasonBox(), { target: { value: "모의 사유" } });
    fireEvent.click(submitBtn());
    const dialog = await screen.findByRole("dialog");
    expect(sent.body).toBeUndefined();
    expect(within(dialog).queryByText(/승인되지 않은 채/)).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: L.review.confirm_submit }));
    await waitFor(() => expect(currentPath()).toBe(`/runs/${RID_R2}/progress`));
    const decisions = (sent.body as { decisions: { request_id: string; action: string; payload: unknown }[] }).decisions;
    expect(decisions).toHaveLength(6);
    expect(new Set(decisions.map((d) => d.request_id)).size).toBe(6);
    expect(decisions.every((d) => d.action === "approve")).toBe(true);
    expect(decisions.map((d) => d.payload)).toContainEqual({ interpretation: "B" });
  });

  it("warns before approving when some waiting requests stay unselected, naming how many", async () => {
    await openDecisions();
    const sent = captureDecisions();
    pickAction("approve");
    for (const name of [/모델 매핑/, /상업운전개시일 해석/, /VL_조건서/, /원상복구 규칙/]) fireEvent.click(screen.getByRole("checkbox", { name }));
    expect(screen.getByText("남은 4건은 승인되지 않은 채 발행 단계로 넘어갑니다.")).toBeTruthy();
    fireEvent.change(reasonBox(), { target: { value: "일부만" } });
    fireEvent.click(submitBtn());
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("남은 4건은 승인되지 않은 채 발행 단계로 넘어갑니다.")).toBeTruthy();
    expect(sent.body).toBeUndefined();
    fireEvent.click(within(dialog).getByRole("button", { name: L.review.confirm_submit }));
    await waitFor(() => expect(sent.body).toBeDefined());
    expect((sent.body as { decisions: unknown[] }).decisions).toHaveLength(2);
  });

  it("confirms the run with one request-less approve when no request is waiting (F-04)", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/runs/:rid/review`, () => HttpResponse.json({ locked: false, requests: [] })));
    checkAll(RID_R2, MOCK_USERS.reviewer.id);
    render(wrap(<DecisionScreen rid={RID_R2} />));
    await screen.findByText(L.review.requests_none);
    const sent = captureDecisions();
    const button = await screen.findByRole("button", { name: L.review.confirm_run });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(L.review.reason_required)).toBeTruthy();
    expect(screen.queryByText(L.review.target_none)).toBeNull();
    fireEvent.change(reasonBox(), { target: { value: "판정 확인함" } });
    fireEvent.click(button);
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: L.review.confirm_submit }));
    await waitFor(() => expect(currentPath()).toBe(`/runs/${RID_R2}/progress`));
    expect(sent.body).toEqual({ decisions: [{ action: "approve", reason: "판정 확인함", payload: {} }] });
  });

  it("keeps the normal submit button while a request is waiting", async () => {
    await openDecisions();
    expect(screen.queryByRole("button", { name: L.review.confirm_run })).toBeNull();
    expect(submitBtn()).toBeTruthy();
  });

  it("sends revise for one rule or interpretation with only the filled RuleRevision fields", async () => {
    await openDecisions();
    const sent = captureDecisions();
    pickAction("revise");
    // D-41: a mapping cannot be revised, only rules and interpretations.
    expect(screen.queryByRole("radio", { name: /모델 매핑/ })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /가용률 규칙/ }));
    fireEvent.change(reasonBox(), { target: { value: "수정 사유" } });
    expect(screen.getByText(L.review.revise_required)).toBeTruthy();
    expect(screen.getByText(L.review.f_threshold_hint)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(L.review.f_threshold), { target: { value: "[1]" } });
    expect(screen.getByText(L.review.threshold_invalid)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(L.review.f_threshold), { target: { value: '{"value": 0.9, "unit": "ratio"}' } });
    fireEvent.change(screen.getByLabelText(L.review.f_metric), { target: { value: "availability" } });
    fireEvent.click(submitBtn());
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.confirm_submit }));
    await waitFor(() => expect(sent.body).toBeDefined());
    expect(sent.body).toMatchObject({ decisions: [{ action: "revise", reason: "수정 사유", payload: { metric: "availability", threshold: { value: 0.9, unit: "ratio" } }, request_id: expect.any(String) }] });
  });

  it("sends reject, supplement with the requested items, and reject_run", async () => {
    await openDecisions();
    const sent = captureDecisions();
    const send = async () => {
      fireEvent.click(submitBtn());
      fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.confirm_submit }));
      await waitFor(() => expect(sent.body).toBeDefined());
      const b = sent.body;
      sent.body = undefined;
      resetNavigation(`/runs/${RID_R2}/review/decide`);
      return b;
    };
    pickAction("reject");
    fireEvent.click(screen.getByRole("checkbox", { name: /모델 매핑/ }));
    fireEvent.change(reasonBox(), { target: { value: "모의 반려" } });
    expect(await send()).toMatchObject({ decisions: [{ action: "reject", reason: "모의 반려", payload: {} }] });

    pickAction("supplement");
    fireEvent.change(reasonBox(), { target: { value: "모의 보완" } });
    expect(submitBtn().disabled).toBe(true);
    expect(screen.getByText(L.review.supplement_required)).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: L.document_role.actuals }));
    expect(await send()).toMatchObject({ decisions: [{ action: "supplement", reason: "모의 보완", payload: { requested_items: ["actuals"] } }] });

    pickAction("reject_run");
    fireEvent.change(reasonBox(), { target: { value: "모의 실행 반려" } });
    const last = (await send()) as { decisions: { request_id?: string }[] };
    expect(last).toMatchObject({ decisions: [{ action: "reject_run", reason: "모의 실행 반려", payload: {} }] });
    expect(last.decisions[0]!.request_id).toBeUndefined();
  });

  it("shows the lock notice and disables submission while the checklist is incomplete", async () => {
    render(wrap(<DecisionScreen rid={RID_R2} />));
    expect(await screen.findByText(new RegExp(L.review.locked))).toBeTruthy();
    expect(submitBtn().disabled).toBe(true);
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
  });

  it("shows the lock message when the server answers 409", async () => {
    await openDecisions();
    server.use(http.post(`${MOCK_API_BASE}/v1/runs/:rid/decisions`, () => HttpResponse.json(errorBody("CHECKLIST_LOCKED", "locked"), { status: 409 })));
    pickAction("reject_run");
    fireEvent.change(reasonBox(), { target: { value: "모의 사유" } });
    fireEvent.click(submitBtn());
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.confirm_submit }));
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_error.CHECKLIST_LOCKED);
    expect(currentPath()).not.toContain("progress");
  });

  it("does not let an operator decide", async () => {
    login("operator");
    await openDecisions();
    expect(screen.getByText(L.review.reviewer_only)).toBeTruthy();
    expect(submitBtn().disabled).toBe(true);
    expect((screen.getByRole("radio", { name: new RegExp(`^${L.decision_action.approve}`) }) as HTMLInputElement).disabled).toBe(true);
    expect((reasonBox() as HTMLTextAreaElement).disabled).toBe(true);
  });

  it("shows the server 403 when the role check fails there", async () => {
    await openDecisions();
    server.use(http.post(`${MOCK_API_BASE}/v1/runs/:rid/decisions`, () => HttpResponse.json(errorBody("FORBIDDEN", "no"), { status: 403 })));
    pickAction("reject_run");
    fireEvent.change(reasonBox(), { target: { value: "모의 사유" } });
    fireEvent.click(submitBtn());
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.confirm_submit }));
    expect((await screen.findByRole("alert")).textContent).toBe(L.review.forbidden);
  });
});

describe("mock flow", () => {
  it("moves the run out of waiting_review after a decision", async () => {
    await openDecisions();
    pickAction("supplement");
    fireEvent.click(screen.getByRole("checkbox", { name: L.document_role.actuals }));
    fireEvent.change(reasonBox(), { target: { value: "모의 보완" } });
    fireEvent.click(submitBtn());
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: L.review.confirm_submit }));
    await waitFor(() => expect(decisionsOf(RID_R2)).toHaveLength(1));
    cleanup();
    render(wrap(<ProgressScreen rid={RID_R2} />));
    // The run head no longer prints the status; the supplement note appears only for waiting_supplement.
    expect(await screen.findByText(L.run_progress.supplement_note)).toBeTruthy();
    expect(screen.getAllByRole("link", { name: L.run_progress.next_supplement })[0]!.getAttribute("href")).toContain("/documents");
  });

  it("links the progress screen to the checklist while waiting for review", async () => {
    render(wrap(<ProgressScreen rid={RID_R2} />));
    const steps = await screen.findByRole("navigation", { name: L.run_progress.steps_title });
    const link = await within(steps).findByRole("link", { name: new RegExp(L.review.checklist_title) });
    expect(link.getAttribute("href")).toBe(`/runs/${RID_R2}/review`);
  });
});

describe("review and publish", () => {
  it("shows the report summary and waits for the decision before a draft exists", async () => {
    checkAll(RID_R2, MOCK_USERS.reviewer.id);
    render(wrap(<DecisionScreen rid={RID_R2} />));
    const sig = await screen.findByRole("group", { name: L.review.sig_label });
    expect(within(sig).getByText(L.review.draft_pending)).toBeTruthy();
    expect(sig.querySelector('[data-verdict-count="suspected_breach"]')?.textContent).toContain("1");
    expect(await screen.findByText(new RegExp(L.review.all_checked_line.split(" {")[0]!.replace("✓ ", "")))).toBeTruthy();
    expect(screen.queryByRole("button", { name: L.review.publish })).toBeNull();
  });

  it("publishes with the opinion and follow-ups once the run waits at the publish gate", async () => {
    checkAll(RID_R2, MOCK_USERS.reviewer.id);
    setRunStatus(RID_R2, "waiting_publish");
    render(wrap(<DecisionScreen rid={RID_R2} />));
    const read = await screen.findByRole("button", { name: L.review.read_report });
    fireEvent.click(read);
    expect(await screen.findByRole("dialog")).toBeTruthy();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: L.review.close }));
    fireEvent.change(screen.getByRole("textbox", { name: L.review.comment_title }), { target: { value: "근거 확인함" } });
    fireEvent.click(screen.getByRole("button", { name: L.review.add_follow }));
    fireEvent.change(screen.getByRole("textbox", { name: L.review.col_item }), { target: { value: "정전 기록 받기" } });
    expect(screen.getByText(L.review.follow_gap.replace("{count}", "1"))).toBeTruthy();
    const publish = screen.getByRole("button", { name: L.review.publish }) as HTMLButtonElement;
    await waitFor(() => expect(publish.disabled).toBe(false));
    fireEvent.click(publish);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(L.review.publish_confirm_gap.replace("{count}", "1"))).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: L.review.publish }));
    await waitFor(() => expect(publishOf(RID_R2)).toEqual({ comment: "근거 확인함", follow_ups: [{ item: "정전 기록 받기", owner: null, due: null }] }));
    expect(await screen.findByText(L.review.published_line.replace("{n}", "1"))).toBeTruthy();
  });

  it("offers the next due period's intake after publishing, filled with that asset and period", async () => {
    setRunStatus(RID_R2, "published");
    render(wrap(<DecisionScreen rid={RID_R2} />));
    // R2 refers to 2030-06-30; of the asset's due periods the quarter ending 2030-09-30 comes before the year ending 2031-03-31.
    const link = await screen.findByRole("link", { name: new RegExp(L.review.next_intake.replace("{period}", "2030/31 2분기")) });
    expect(link.getAttribute("href")).toBe(`/runs/new?project_id=${PID_VL}&start=2030-07-01&end=2030-09-30`);
    expect(screen.getAllByRole("link", { name: new RegExp(L.review.next_intake.split(" {")[0]!) })).toHaveLength(1);
  });

  it("draws no intake button when no due period follows this check", async () => {
    setRunStatus(RID_R2, "published");
    server.use(http.get(`${MOCK_API_BASE}/v1/checks/due`, () => HttpResponse.json({ items: [], total: 0 })));
    render(wrap(<DecisionScreen rid={RID_R2} />));
    await screen.findByText(L.review.published_line.replace("{n}", "1"));
    await waitFor(() => expect(screen.queryByRole("link", { name: new RegExp(L.review.next_intake.split(" {")[0]!) })).toBeNull());
  });

  it("lists the draft's watchlist proposals with task, timing, verdict and a proposal state", async () => {
    checkAll(RID_R2, MOCK_USERS.reviewer.id);
    setRunStatus(RID_R2, "waiting_publish");
    render(wrap(<DecisionScreen rid={RID_R2} />));
    const box = await waitFor(() => {
      const el = document.querySelector('[data-part="watchlist"]');
      if (!el) throw new Error("watchlist missing");
      return el as HTMLElement;
    });
    expect(within(box).getByText(L.review.watch_title)).toBeTruthy();
    const rows = within(box).getAllByRole("row");
    expect(rows.length).toBeGreaterThan(1);
    expect(within(box).getByRole("heading", { level: 2 }).textContent).toContain(`${rows.length - 1}건`);
    const heads = within(box).getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual([L.review.watch_col_task, L.review.watch_col_when, L.review.watch_col_verdict, L.review.watch_col_state]);
    expect(within(rows[1]!).getByText(L.review.watch_state_proposed)).toBeTruthy();
    expect(rows[1]!.querySelector("[data-verdict]")).not.toBeNull();
  });

  it("does not let an operator publish", async () => {
    login("operator");
    setRunStatus(RID_R2, "waiting_publish");
    render(wrap(<DecisionScreen rid={RID_R2} />));
    await screen.findByRole("button", { name: L.review.read_report });
    expect((screen.getByRole("button", { name: L.review.publish }) as HTMLButtonElement).disabled).toBe(true);
  });
});
