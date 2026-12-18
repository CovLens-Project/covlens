import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS, errorBody } from "../mocks/handlers";
import { server } from "../mocks/server";
import { RID_R2 } from "../mocks/findings";
import { currentPath, resetNavigation } from "../mocks/navigation";
import { PUB_AT2, PUB_VL1 } from "../mocks/reports";
import { checkAll, closeReasonOf } from "../mocks/review";
import { peekRun, resetRuns, setRunStatus } from "../mocks/runs";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { ReportsScreen } from "./(app)/reports/ReportsScreen";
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
  resetNavigation(`/runs/${RID_R2}/review/decide`);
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

const openBtn = () => screen.findByRole("button", { name: L.review.reject_open });
const submitBtn = () => within(screen.getByRole("dialog")).getByRole("button", { name: L.review.reject_submit }) as HTMLButtonElement;
const reasonBox = () => screen.getByRole("textbox", { name: L.review.reject_reason }) as HTMLTextAreaElement;

describe("ending a run without publishing", () => {
  it("shows the button to a reviewer only", async () => {
    render(wrap(<DecisionScreen rid={RID_R2} />));
    expect(await openBtn()).toBeTruthy();
    cleanup();
    login("operator");
    render(wrap(<DecisionScreen rid={RID_R2} />));
    await screen.findByRole("button", { name: L.review.publish });
    expect(screen.queryByRole("button", { name: L.review.reject_open })).toBeNull();
  });

  it("is also offered while the run waits for a supplement", async () => {
    setRunStatus(RID_R2, "waiting_supplement");
    render(wrap(<DecisionScreen rid={RID_R2} />));
    expect(await openBtn()).toBeTruthy();
  });

  it("blocks submitting an empty or blank reason and warns it cannot be undone", async () => {
    render(wrap(<DecisionScreen rid={RID_R2} />));
    fireEvent.click(await openBtn());
    expect(screen.getByText(L.review.reject_warn)).toBeTruthy();
    expect(submitBtn().disabled).toBe(true);
    fireEvent.change(reasonBox(), { target: { value: "   " } });
    expect(submitBtn().disabled).toBe(true);
    fireEvent.change(reasonBox(), { target: { value: "자료 부족" } });
    expect(submitBtn().disabled).toBe(false);
  });

  it("posts the reason as typed, then shows the closed run on the progress screen", async () => {
    const sent: { body?: unknown } = {};
    server.use(
      http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:reject`, async ({ request }) => {
        sent.body = await request.json();
        setRunStatus(RID_R2, "rejected");
        return HttpResponse.json({ status: "rejected" });
      }),
    );
    render(wrap(<DecisionScreen rid={RID_R2} />));
    fireEvent.click(await openBtn());
    fireEvent.change(reasonBox(), { target: { value: "계약 변경으로 재점검 필요" } });
    fireEvent.click(submitBtn());
    await waitFor(() => expect(currentPath()).toBe(`/runs/${RID_R2}/progress`));
    expect(sent.body).toEqual({ reason: "계약 변경으로 재점검 필요" });
  });

  it("the mock handler ends the run and keeps the reason", async () => {
    render(wrap(<DecisionScreen rid={RID_R2} />));
    fireEvent.click(await openBtn());
    fireEvent.change(reasonBox(), { target: { value: "사유" } });
    fireEvent.click(submitBtn());
    await waitFor(() => expect(peekRun(RID_R2)?.status).toBe("rejected"));
    expect(closeReasonOf(RID_R2)).toBe("사유");
  });

  it("shows the Korean error for a 409 and keeps the dialog open", async () => {
    server.use(http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:reject`, () => HttpResponse.json(errorBody("RUN_NOT_CLOSABLE", "run cannot be closed"), { status: 409 })));
    render(wrap(<DecisionScreen rid={RID_R2} />));
    fireEvent.click(await openBtn());
    fireEvent.change(reasonBox(), { target: { value: "사유" } });
    fireEvent.click(submitBtn());
    const alert = await within(screen.getByRole("dialog")).findByRole("alert");
    expect(alert.textContent).toBe(L.api_error.RUN_NOT_CLOSABLE);
    expect(currentPath()).toBe(`/runs/${RID_R2}/review/decide`);
  });

  it("shows the Korean error for a 422", async () => {
    server.use(http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:reject`, () => HttpResponse.json(errorBody("REASON_REQUIRED", "reason required"), { status: 422 })));
    render(wrap(<DecisionScreen rid={RID_R2} />));
    fireEvent.click(await openBtn());
    fireEvent.change(reasonBox(), { target: { value: "사유" } });
    fireEvent.click(submitBtn());
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_error.REASON_REQUIRED);
  });
});

describe("market summary on an issued report", () => {
  it("shows the reference section with grouped numbers, days, source and the not-a-verdict note", async () => {
    render(wrap(<PublicationScreen pubid={PUB_VL1} />));
    const section = (await screen.findByRole("heading", { name: L.publication.market_title })).closest("li") as HTMLElement;
    expect(within(section).getByText(L.publication.market_note)).toBeTruthy();
    expect(section.textContent).toContain(L.market_indicator.MID);
    expect(section.textContent).toContain("자료 있는 날 90/91일");
    expect(section.textContent).toMatch(/APX 시장 지수\(£\/MWh\) · 평균 61\.40 · 최소 38\.10 · 최대 92\.75 · 4,320건/);
    expect(section.textContent).toMatch(/N2EX 시장 지수\(£\/MWh\) · 평균 1,061\.40 · 최소 1,038\.10 · 최대 1,092\.75 · 4,320건/);
    expect(section.textContent).toContain("Contains BMRS data");
  });

  it("hides the section when market is null (old publication) or empty", async () => {
    render(wrap(<PublicationScreen pubid={PUB_AT2} />));
    await screen.findByRole("heading", { name: L.publication.questionnaire });
    expect(screen.queryByRole("heading", { name: L.publication.market_title })).toBeNull();
  });

  it("puts the same section into the downloaded HTML", async () => {
    resetNavigation("/reports");
    let blob: Blob | undefined;
    URL.createObjectURL = vi.fn((b: Blob | MediaSource) => {
      blob = b as Blob;
      return "blob:mock";
    });
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    render(wrap(<ReportsScreen />));
    fireEvent.click(await screen.findByRole("button", { name: L.report_list.download }));
    const html = await new Promise<string>((resolve) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result));
      r.readAsText(blob!);
    });
    expect(html).toContain(L.publication.market_title);
    expect(html).toContain("4,320건");
    expect(html).toContain("Contains BMRS data");
  });
});
