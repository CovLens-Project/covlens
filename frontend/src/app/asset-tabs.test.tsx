import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_USERS } from "../mocks/handlers";
import { PID_AT, PID_VL } from "../mocks/data";
import { resetNavigation } from "../mocks/navigation";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { ActualsScreen } from "./(app)/projects/[pid]/actuals/ActualsScreen";
import { ResultsScreen } from "./(app)/projects/[pid]/results/ResultsScreen";
import { HistoryScreen } from "./(app)/projects/[pid]/history/HistoryScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetNavigation(`/projects/${PID_VL}`);
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
});

describe("asset tabs", () => {
  it("lists actuals snapshots with their nature and a source link", async () => {
    render(wrap(<ActualsScreen pid={PID_VL} />));
    expect(await screen.findByText("분기 가용률·정전 기록")).toBeTruthy();
    expect(screen.getByText(L.actual_nature.public_data)).toBeTruthy();
    expect(screen.getAllByRole("link", { name: L.projects.to_source })).toHaveLength(1);
  });

  it("shows the empty actuals text for an asset without snapshots", async () => {
    render(wrap(<ActualsScreen pid={PID_AT} />));
    expect(await screen.findByText(L.projects.no_actuals)).toBeTruthy();
  });

  it("shows the latest run's verdicts and links to the full findings table", async () => {
    render(wrap(<ResultsScreen pid={PID_VL} />));
    const link = await screen.findByRole("link", { name: L.projects.open_findings });
    expect(link.getAttribute("href")).toBe("/runs/90000000-0000-4000-8000-0000000000f2/findings");
    expect((await screen.findAllByRole("row")).length).toBeGreaterThan(1);
    // The verdict table keeps the flags of each row.
    expect((await screen.findAllByText(L.flag.pending_approval)).length).toBeGreaterThan(0);
    expect(screen.getAllByText(L.flag.human_check).length).toBeGreaterThan(0);
  });

  it("shows the review strip under the tabs with a link to the first review item", async () => {
    render(wrap(<ResultsScreen pid={PID_VL} />));
    const band = (await screen.findByText(L.projects.review_band_title)).closest("div") as HTMLElement;
    const open = within(band).getByRole("link", { name: new RegExp(`^${L.projects.open_first_review}`) });
    expect(open.getAttribute("href")).toBe("/runs/90000000-0000-4000-8000-0000000000f2/review");
  });

  it("words the strip from the stored review tally and ends the results tab with the intake time", async () => {
    render(wrap(<ResultsScreen pid={PID_VL} />));
    const band = (await screen.findByText(L.projects.review_band_title)).closest("div") as HTMLElement;
    expect(band.textContent).toContain("담당자가 결정할 항목이 2건, 읽고 넘길 항목이 3건 있습니다");
    // 2030-10-01T00:30Z is 09:30 in Korea.
    expect(await screen.findByText("10-01 09:30 접수")).toBeTruthy();
  });

  it("shows the empty results text for an asset that was never checked", async () => {
    render(wrap(<ResultsScreen pid={PID_AT} />));
    expect(await screen.findByText(L.projects.no_results)).toBeTruthy();
  });

  it("lists runs and published reports of the asset", async () => {
    render(wrap(<HistoryScreen pid={PID_VL} />));
    expect(await screen.findByRole("button", { name: "VL-001-R1" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "VL-001-R2" })).toBeTruthy();
    expect(await screen.findByText("VL-001-R1 · v1")).toBeTruthy();
    expect(screen.getByText(L.projects.report_published)).toBeTruthy();
  });
});
