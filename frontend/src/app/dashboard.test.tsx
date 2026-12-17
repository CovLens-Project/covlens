import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS, errorBody } from "../mocks/handlers";
import { PID_AT, PID_VL } from "../mocks/data";
import { dashboard } from "../mocks/dashboard";
import { currentPath, currentQuery, resetNavigation } from "../mocks/navigation";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { Dashboard } from "./(app)/_dashboard/Dashboard";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetNavigation("/");
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

describe("dashboard", () => {
  it("shows the five KPI cards, check status, to-dos, risky assets and recent runs", async () => {
    render(wrap(<Dashboard />));
    expect(await screen.findByRole("heading", { level: 1, name: L.dashboard.title })).toBeTruthy();
    const kpi = (key: string) => document.querySelector(`[data-kpi="${key}"]`)?.textContent ?? "";
    expect(await screen.findByText(L.dashboard.kpi_assets)).toBeTruthy();
    expect(kpi("assets")).toContain("2");
    expect(kpi("checks")).toContain("1 / 2");
    expect(kpi("breach")).toContain(L.dashboard.kpi_breach);
    expect(kpi("review")).toContain("5");
    expect(document.querySelectorAll("[data-todo]")).toHaveLength(6);
    const first = document.querySelector('[data-todo="follow_up"]') as HTMLElement;
    expect(within(first).getByText(L.todo_kind.decision)).toBeTruthy();
    expect(first.textContent).toContain(L.dashboard.overdue);
    const mapping = document.querySelector('[data-todo="mapping_approval"]') as HTMLElement;
    expect(within(mapping).getByText("재무모델 셀 매핑 8건 승인")).toBeTruthy();
    expect(within(mapping).getByRole("link").getAttribute("href")).toBe(`/projects/${PID_AT}/rules?tab=mappings`);
    expect(screen.getAllByRole("link", { name: "Viking Link" })[0]?.getAttribute("href")).toBe(`/projects/${PID_VL}`);
    expect(screen.getByText("VL-001-R2")).toBeTruthy();
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
  });

  it("lists the stored non-normal findings first as numbered rows with the verdict badge and a link to the detail", async () => {
    render(wrap(<Dashboard />));
    expect(await screen.findByText(L.dashboard.attention_title)).toBeTruthy();
    const rows = Array.from(document.querySelectorAll("[data-attention]")) as HTMLElement[];
    const expected = dashboard("2030q2").attention_findings ?? [];
    expect(rows).toHaveLength(expected.length);
    expect(expected.length).toBeGreaterThan(0);
    expect(document.querySelectorAll('[data-group="attention"] > li')).toHaveLength(expected.length);
    expect(rows.every((r) => r.getAttribute("data-attention") !== "normal")).toBe(true);
    const first = expected[0]!;
    expect(within(rows[0]!).getByText(L.verdict[first.finding.verdict])).toBeTruthy();
    expect(rows[0]!.textContent).toContain(first.period_label);
    expect(rows[0]!.textContent).toContain(first.project.name);
    expect(within(rows[0]!).getByRole("link").getAttribute("href")).toBe(`/runs/${first.finding.run_id}/findings/${first.finding.id}`);
    expect(within(rows[0]!).getByRole("link").textContent).toContain(L.dashboard.attention_open);
    // The count in the heading adds the findings to the to-dos.
    expect(screen.getByText(`${expected.length + 6}건`)).toBeTruthy();
  });

  it("falls back to start ~ end for a null period label, shows - for null counts, and reads an ISO range as a range", async () => {
    const base = dashboard("2030q2");
    const run = { ...base.risky_assets[0]!.latest_run!, period_label: null, counts: null, period_start: "2030-04-01", period_end: "2030-06-30" };
    server.use(
      http.get(`${MOCK_API_BASE}/v1/dashboard`, () =>
        HttpResponse.json({
          ...base,
          risky_assets: [{ ...base.risky_assets[0]!, latest_run: run }],
          recent_runs: [{ ...base.recent_runs[0]!, period_label: "2025-04-01/2026-03-31" }],
        }),
      ),
    );
    render(wrap(<Dashboard />));
    expect(await screen.findByText("2030-04-01 ~ 2030-06-30")).toBeTruthy();
    expect(await screen.findByText("2025-04-01 ~ 2026-03-31")).toBeTruthy();
    expect(screen.queryByText(L.projects.no_verdict)).toBeNull();
    expect(document.body.textContent).not.toContain("2025-04-01/2026-03-31");
  });

  it("puts the chosen period in the URL", async () => {
    render(wrap(<Dashboard />));
    const select = await screen.findByLabelText(L.dashboard.period);
    fireEvent.change(select, { target: { value: "2030q2" } });
    expect(currentPath()).toBe("/");
    expect(currentQuery()).toContain("period=2030q2");
  });

  it("shows the load error when the dashboard fails", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/dashboard`, () => HttpResponse.json(errorBody("BOOM", "x"), { status: 500 })));
    render(wrap(<Dashboard />));
    expect((await screen.findByRole("alert")).textContent).toBe(L.dashboard.load_error);
  });
});
