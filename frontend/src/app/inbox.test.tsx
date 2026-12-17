import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { server } from "../mocks/server";
import { FUID_DONE, FUID_OPEN, followUpOf } from "../mocks/follow-ups";
import { PID_AT } from "../mocks/data";
import { currentQuery, resetNavigation } from "../mocks/navigation";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { FollowUpScreen } from "./(app)/reviews/FollowUpScreen";
import { InboxScreen } from "./(app)/reviews/InboxScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const L = LABELS_KO;
const I = L.inbox;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetNavigation("/reviews");
  setSession({ token: "mock-token-reviewer", user: MOCK_USERS.reviewer });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
});

describe("review queue (follow-ups)", () => {
  it("lists open follow-ups by default with report, owner, due and an overdue tag", async () => {
    render(wrap(<InboxScreen />));
    const open = await screen.findAllByRole("link", { name: I.open_btn });
    expect(open).toHaveLength(1);
    expect(open[0]?.getAttribute("href")).toBe(`/reviews/${FUID_OPEN}`);
    const row = open[0]?.closest("tr") as HTMLElement;
    expect(within(row).getByText("2030/31 1분기 · v1")).toBeTruthy();
    expect(within(row).getByText("자산운용팀")).toBeTruthy();
    expect(within(row).getByText(I.overdue)).toBeTruthy();
  });

  it("lists the open review requests of waiting runs, each opening its decision screen", async () => {
    render(wrap(<InboxScreen />));
    const panel = await screen.findByRole("region", { name: new RegExp(`^${I.pre_title}`) });
    const opens = await within(panel).findAllByRole("link", { name: new RegExp(`^${I.pre_open}`) });
    expect(opens.length).toBeGreaterThan(0);
    expect(opens[0]?.getAttribute("href")).toMatch(/^\/runs\/[0-9a-f-]+\/review$/);
    expect(within(panel).getByText(I.pre_help)).toBeTruthy();
  });

  it("filters by status and asset through the URL", async () => {
    render(wrap(<InboxScreen />));
    await screen.findAllByRole("link", { name: I.open_btn });
    fireEvent.change(screen.getByLabelText(I.f_status), { target: { value: "done" } });
    expect(currentQuery()).toBe("state=done");
    expect(await screen.findByText(I.done, { selector: "span" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText(I.f_status), { target: { value: "all" } });
    expect(screen.getAllByRole("link", { name: I.open_btn })).toHaveLength(2);
    fireEvent.change(screen.getByLabelText(I.f_asset), { target: { value: PID_AT } });
    expect(screen.getAllByRole("link", { name: I.open_btn })).toHaveLength(1);
    fireEvent.change(screen.getByLabelText(I.f_status), { target: { value: "overdue" } });
    expect(screen.getByText(I.empty)).toBeTruthy();
    expect(screen.getByText(I.empty_hint)).toBeTruthy();
  });
});

describe("one follow-up", () => {
  it("shows the basis snapshot: origin, who set it, findings through the badge, cause and clauses", async () => {
    render(wrap(<FollowUpScreen fuid={FUID_OPEN} />));
    expect(await screen.findByRole("heading", { name: "운영사에 보호계전기 오동작 재발 방지 조치 결과 받기" })).toBeTruthy();
    for (const k of ["b_origin", "b_who", "b_findings", "b_cause", "b_rules", "b_comment"] as const) expect(screen.getByText(I[k])).toBeTruthy();
    expect(screen.getByText(L.follow_up_source.cause_edited)).toBeTruthy();
    expect(screen.getByText(L.verdict.suspected_breach)).toBeTruthy();
    expect(screen.getByText(L.hypothesis_outcome.uncertain)).toBeTruthy();
    expect(screen.getByRole("link", { name: I.view_report }).getAttribute("href")).toMatch(/^\/reports\?project=/);
    expect(document.querySelectorAll('[data-evidence-kind="clause"]')).toHaveLength(2);
  });

  it("shows stored codes in Korean: item key, reason codes, cause status and the log lines", async () => {
    const base = followUpOf(FUID_OPEN)!;
    server.use(
      http.get(`${MOCK_API_BASE}/v1/follow-ups/:fuid`, () =>
        HttpResponse.json({
          ...base,
          findings: [{ title: "slot:cod", verdict: "undeterminable", note: "COMPLIANCE_NOT_MET, NO_EVIDENCE" }],
          cause_status: "unexplained",
          log: [
            { at: "2030-07-15T01:00:00Z", actor: "00000000-0000-4000-8000-000000000002", text: "owner: - -> 리스크관리팀" },
            { at: "2030-07-15T02:00:00Z", actor: "system:publish", text: "reopened" },
          ],
        }),
      ),
    );
    render(wrap(<FollowUpScreen fuid={FUID_OPEN} />));
    expect(await screen.findByText(`${L.reason_code.COMPLIANCE_NOT_MET} · ${L.reason_code.NO_EVIDENCE}`)).toBeTruthy();
    expect(screen.getByText(L.cause_status.unexplained)).toBeTruthy();
    expect(screen.getByText(`${I.owner}: - → 리스크관리팀`)).toBeTruthy();
    expect(screen.getByText(I.log_reopened)).toBeTruthy();
    expect(screen.getByText(new RegExp(`· ${I.log_system}$`))).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/slot:cod|COMPLIANCE_NOT_MET|unexplained|owner: -|reopened/);
  });

  it("shows the server's display title for a finding instead of its synthetic key", async () => {
    const base = followUpOf(FUID_OPEN)!;
    server.use(
      http.get(`${MOCK_API_BASE}/v1/follow-ups/:fuid`, () =>
        HttpResponse.json({ ...base, findings: [{ title: "vl.availability/OUT-7", display_title: "가용률 · 정전 OUT-7", verdict: "caution", note: null }] }),
      ),
    );
    render(wrap(<FollowUpScreen fuid={FUID_OPEN} />));
    expect(await screen.findByText("가용률 · 정전 OUT-7")).toBeTruthy();
    expect(document.body.textContent).not.toContain("vl.availability/OUT-7");
  });

  it("needs a note to record or close, then closes with the note in the log", async () => {
    render(wrap(<FollowUpScreen fuid={FUID_OPEN} />));
    const close = await screen.findByRole("button", { name: I.close });
    expect((close as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(I.note), { target: { value: "운영사 회신 받음" } });
    fireEvent.click(close);
    expect(await screen.findByRole("button", { name: I.reopen })).toBeTruthy();
    expect(screen.getByText("끝냄 · 운영사 회신 받음")).toBeTruthy();
    expect(followUpOf(FUID_OPEN)?.status).toBe("done");
  });

  it("records an owner change in the log", async () => {
    render(wrap(<FollowUpScreen fuid={FUID_OPEN} />));
    const owner = await screen.findByLabelText(I.owner);
    fireEvent.change(owner, { target: { value: "리스크관리팀" } });
    fireEvent.blur(owner);
    await waitFor(() => expect(followUpOf(FUID_OPEN)?.owner).toBe("리스크관리팀"));
    expect(await screen.findByText("담당 자산운용팀 → 리스크관리팀")).toBeTruthy();
  });

  it("is read-only for an operator", async () => {
    setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
    render(wrap(<FollowUpScreen fuid={FUID_DONE} />));
    expect(await screen.findByText(I.reviewer_only)).toBeTruthy();
    expect(screen.queryByRole("button", { name: I.reopen })).toBeNull();
    expect(screen.queryByLabelText(I.note)).toBeNull();
  });
});
