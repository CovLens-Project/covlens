import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_USERS } from "../mocks/handlers";
import { PID_AT } from "../mocks/data";
import { RID_R2 } from "../mocks/findings";
import { currentQuery, resetNavigation } from "../mocks/navigation";
import { PUB_AT1 } from "../mocks/reports";
import { setRunStatus } from "../mocks/runs";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { ReportsScreen } from "./(app)/reports/ReportsScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const R = LABELS_KO.report_list;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetNavigation("/reports");
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
});

const table = () => screen.getByRole("table");

describe("reports", () => {
  it("lists issued reports newest first and previews the latest one", async () => {
    render(wrap(<ReportsScreen />));
    expect(await screen.findAllByRole("button", { name: R.view })).toHaveLength(3);
    expect(within(table()).getByText(R.state_superseded)).toBeTruthy();
    expect(await screen.findByRole("heading", { name: R.pub_title.replace("{version}", "1") })).toBeTruthy();
    expect(screen.getByText("가용률 88% - 위반 의심 (기준 89% 미달, 여유 -1%p)")).toBeTruthy();
    expect(screen.getByRole("link", { name: R.related_run }).getAttribute("href")).toBe("/history?run=90000000-0000-4000-8000-0000000000f1");
    expect(screen.getByRole("button", { name: R.download })).toBeTruthy();
    expect(screen.getByText(R.no_external)).toBeTruthy();
  });

  it("filters by asset, period and state with pressed chips kept in the URL", async () => {
    render(wrap(<ReportsScreen />));
    await screen.findAllByRole("button", { name: R.view });
    fireEvent.click(screen.getByRole("button", { name: "AT Solar" }));
    expect(currentQuery()).toBe(`project=${PID_AT}`);
    expect(screen.getAllByRole("button", { name: R.view })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: R.state_superseded }));
    expect(screen.getAllByRole("button", { name: R.view })).toHaveLength(1);
    expect(screen.getByRole("button", { name: R.state_superseded }).getAttribute("aria-pressed")).toBe("true");
  });

  it("opens the previous version from the newer one", async () => {
    resetNavigation(`/reports?project=${PID_AT}`);
    render(wrap(<ReportsScreen />));
    fireEvent.click(await screen.findByRole("button", { name: R.prev_version.replace("{version}", "1") }));
    expect(currentQuery()).toContain(`sel=pub%3A${PUB_AT1}`);
    expect(await screen.findByText("준공 확인 - 판단 불가 (확인서 미접수)")).toBeTruthy();
  });

  it("shows a run at the publish gate as a draft that points to the review step", async () => {
    setRunStatus(RID_R2, "waiting_publish");
    render(wrap(<ReportsScreen />));
    fireEvent.click(await screen.findByRole("button", { name: R.view_draft }));
    expect(await screen.findByText(R.draft_tag)).toBeTruthy();
    expect(screen.getByRole("link", { name: R.go_publish }).getAttribute("href")).toBe(`/runs/${RID_R2}/review/decide`);
  });
});
