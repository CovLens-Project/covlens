import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { PID_VL } from "../mocks/data";
import { RID_R2, listFindings } from "../mocks/findings";
import { resetNavigation } from "../mocks/navigation";
import { resetRuns } from "../mocks/runs";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { ProgressScreen } from "./(app)/runs/[rid]/progress/ProgressScreen";
import { FindingsScreen } from "./(app)/runs/[rid]/findings/FindingsScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));
vi.mock("../lib/polling", () => ({ POLL_INTERVAL_MS: 20 }));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetRuns();
  resetNavigation("/runs/r1/progress");
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

function serveRun(status: string, warnings: { code: string; message: string }[] = []) {
  server.use(
    http.get(`${MOCK_API_BASE}/v1/runs/:rid`, () =>
      HttpResponse.json({
        id: "r1", run_no: "RUN-G11", project: { id: PID_VL, code: "VL-001", name: "Viking Link" },
        period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, reference_date: "2030-06-30", status, counts: {},
        created_at: "2030-10-01T09:00:00Z", updated_at: "2030-10-01T09:00:00Z", steps: [], inputs: [], exclusions: [], missing: [], warnings,
      }),
    ),
  );
}

// The grey strip is the only element with role=status that holds the bold state.
const strip = async (title: string) => (await screen.findByText(title, { selector: "b" })).closest("div") as HTMLElement;

describe("run strip for every status", () => {
  it.each(["queued", "running"])("shows %s as running with no button", async (status) => {
    serveRun(status);
    render(wrap(<ProgressScreen rid="r1" />));
    const box = await strip(L.run_progress.hold_running_title);
    expect(box.textContent).toContain(L.run_progress.hold_running_note);
    expect(within(box).queryByRole("link")).toBeNull();
  });

  it("offers the documents tab while waiting for a supplement", async () => {
    serveRun("waiting_supplement");
    render(wrap(<ProgressScreen rid="r1" />));
    const box = await strip(L.run_progress.hold_supplement_title);
    expect(box.textContent).toContain(L.run_progress.hold_supplement_note);
    expect(within(box).getByRole("link", { name: new RegExp(L.run_progress.next_supplement) }).getAttribute("href")).toBe(`/projects/${PID_VL}/documents`);
  });

  it("links a published run to the asset's report list", async () => {
    serveRun("published");
    render(wrap(<ProgressScreen rid="r1" />));
    const box = await strip(L.run_progress.hold_published_title);
    expect(box.textContent).toContain(L.run_progress.hold_published_note);
    expect(within(box).getByRole("link", { name: new RegExp(L.run_progress.hold_published_open) }).getAttribute("href")).toBe(`/reports?project=${PID_VL}`);
  });

  it.each(["rejected", "invalidated"] as const)("shows %s with its status label and the history button", async (status) => {
    serveRun(status);
    render(wrap(<ProgressScreen rid="r1" />));
    const box = await strip(L.run_status[status]);
    expect(box.textContent).toContain(L.run_progress.hold_stopped_note);
    expect(within(box).getByRole("link", { name: new RegExp(L.run_progress.go_history) }).getAttribute("href")).toBe(`/projects/${PID_VL}/history`);
  });

  it("uses the recorded failure reason for a failed run", async () => {
    serveRun("failed", [{ code: "NODE_FAILED", message: "원인 문장" }]);
    render(wrap(<ProgressScreen rid="r1" />));
    const box = await strip(L.run_status.failed);
    expect(box.textContent).toContain("원인 문장");
    expect(box.textContent).not.toContain(L.run_progress.hold_stopped_note);
  });
});

describe("run number stays out of one run's screens", () => {
  it("starts the activity list with the intake, period and no run number", async () => {
    serveRun("waiting_supplement");
    render(wrap(<ProgressScreen rid="r1" />));
    const activity = await screen.findByRole("region", { name: L.run_progress.activity_title });
    expect(activity.textContent).toContain(`${L.run_progress.act_intake} · 2030-04-01 ~ 2030-06-30`);
    expect(document.body.textContent).not.toContain("RUN-G11");
  });

  it("keeps the findings heading free of the run number and links the unexplained row to its cause analysis", async () => {
    resetNavigation(`/runs/${RID_R2}/findings`);
    render(wrap(<FindingsScreen rid={RID_R2} />));
    expect(await screen.findByText(L.findings.heading_sub)).toBeTruthy();
    await screen.findByText("가용률");
    const flagged = listFindings(RID_R2, { input_set_id: null, type: null, state: null }).filter((r) => r.flags.includes("unexplained"));
    expect(flagged.length).toBeGreaterThan(0);
    const links = screen.getAllByRole("link", { name: new RegExp(L.findings.go_explain) });
    expect(links.map((l) => l.getAttribute("href"))).toEqual(flagged.map((f) => `/runs/${RID_R2}/findings/${f.id}#explain`));
  });
});
