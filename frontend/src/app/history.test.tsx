import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PID_AT } from "../mocks/data";
import { RID_R1, RID_R2 } from "../mocks/findings";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { server } from "../mocks/server";
import { currentQuery, resetNavigation } from "../mocks/navigation";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { HistoryScreen } from "./(app)/history/HistoryScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const H = LABELS_KO.history;
const K = LABELS_KO.history_kind;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetNavigation("/history");
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
});

const runsTable = () => screen.getByRole("table");
const feed = () => screen.getByRole("region", { name: H.audit_title });

describe("analysis history", () => {
  it("reads event codes and system actors in Korean", async () => {
    const item = { at: "2030-07-01T09:00:00Z", kind: "rule", project_id: PID_AT, actor: "system:resolve_rules", actor_name: null, run_id: null, run_no: null, rule_version_label: null };
    server.use(
      http.get(`${MOCK_API_BASE}/v1/history`, () =>
        HttpResponse.json({ items: [{ ...item, summary: "rule_extracted" }, { ...item, kind: "data", actor: "agent", summary: "document.registered" }], total: 2 }),
      ),
    );
    render(wrap(<HistoryScreen />));
    expect(await within(feed()).findByText(LABELS_KO.audit_event.rule_extracted, { selector: "b" })).toBeTruthy();
    expect(within(feed()).getByText(LABELS_KO.audit_event["document.registered"], { selector: "b" })).toBeTruthy();
    expect(within(feed()).getByText(new RegExp(`^${H.system} · `))).toBeTruthy();
    expect(feed().textContent).not.toMatch(/rule_extracted|document\.registered|system:/);
  });

  it("lists runs and shows the selected run with its pinned inputs and links", async () => {
    render(wrap(<HistoryScreen />));
    expect(await within(await screen.findByRole("table")).findByRole("button", { name: "VL-001-R2" })).toBeTruthy();
    expect(within(runsTable()).getByRole("button", { name: "VL-001-R1" })).toBeTruthy();
    fireEvent.click(within(runsTable()).getByRole("button", { name: "VL-001-R2" }));
    expect(currentQuery()).toBe(`run=${RID_R2}`);
    const panel = await screen.findByRole("region", { name: H.sel_title.replace("{run}", "VL-001-R2") });
    expect(within(panel).getByText(H.prev.replace("{run}", "VL-001-R1"))).toBeTruthy();
    expect(within(panel).getByRole("link", { name: H.view_findings }).getAttribute("href")).toBe(`/runs/${RID_R2}/findings`);
    expect(await within(panel).findByText("규칙 v1 (승인 6개)")).toBeTruthy();
  });

  it("points the first run to its later run and its published report", async () => {
    resetNavigation(`/history?run=${RID_R1}`);
    render(wrap(<HistoryScreen />));
    const panel = await screen.findByRole("region", { name: H.sel_title.replace("{run}", "VL-001-R1") });
    expect(within(panel).getByText(H.next.replace("{run}", "VL-001-R2"))).toBeTruthy();
    const report = await within(panel).findByRole("link", { name: H.view_report });
    expect(report.getAttribute("href")).toMatch(/^\/reports\?sel=pub%3A/);
  });

  it("narrows runs by search and by asset chip, kept in the URL", async () => {
    render(wrap(<HistoryScreen />));
    await within(await screen.findByRole("table")).findByRole("button", { name: "VL-001-R2" });
    const search = screen.getByRole("searchbox", { name: H.search });
    fireEvent.change(search, { target: { value: "R1" } });
    fireEvent.keyDown(search, { key: "Enter" });
    expect(currentQuery()).toBe("q=R1");
    expect(within(runsTable()).queryByRole("button", { name: "VL-001-R2" })).toBeNull();
    fireEvent.change(search, { target: { value: "" } });
    fireEvent.keyDown(search, { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: "AT Solar" }));
    expect(currentQuery()).toBe(`project=${PID_AT}`);
    expect(await screen.findByText(H.runs_empty)).toBeTruthy();
    expect(screen.getByText(H.runs_empty_hint)).toBeTruthy();
  });

  it("filters the audit feed by kind and pages through 20 rows at a time", async () => {
    render(wrap(<HistoryScreen />));
    expect(await within(feed()).findAllByText("보고서 발행 v1", { selector: "b" })).toHaveLength(2);
    expect(within(feed()).getAllByRole("listitem")).toHaveLength(20);
    fireEvent.click(within(feed()).getByRole("button", { name: "2" }));
    expect(within(feed()).getAllByRole("listitem")).toHaveLength(2);
    fireEvent.click(within(feed()).getByRole("button", { name: `${K.rule} 3` }));
    expect(within(feed()).getAllByRole("listitem")).toHaveLength(3);
    expect(within(feed()).getByText("규칙 VL-AV-02 수정")).toBeTruthy();
  });

  it("opens an audit row in a dialog and steps to older rows", async () => {
    render(wrap(<HistoryScreen />));
    fireEvent.click((await within(feed()).findAllByText("보고서 발행 v1", { selector: "b" }))[0]?.closest("button") as HTMLElement);
    const dialog = screen.getByRole("dialog", { name: H.detail_title });
    expect(within(dialog).getByText(H.d_who_human)).toBeTruthy();
    expect(within(dialog).getByText("VL-001-R1")).toBeTruthy();
    expect(within(dialog).getByText(H.position.replace("{n}", "1").replace("{total}", "22"))).toBeTruthy();
    expect((within(dialog).getByRole("button", { name: H.newer }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(within(dialog).getByRole("button", { name: H.older }));
    expect(within(dialog).getByText("약정 점검 완료 (VL-001-R2)")).toBeTruthy();
    expect(within(dialog).getByText(H.d_who_agent)).toBeTruthy();
  });
});
