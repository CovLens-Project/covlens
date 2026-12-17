import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS } from "../mocks/handlers";
import { RID_R2, findingDetail, listFindings } from "../mocks/findings";
import { resetNavigation } from "../mocks/navigation";
import { resetRuns } from "../mocks/runs";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { FindingDetailScreen } from "./(app)/runs/[rid]/findings/[fid]/FindingDetailScreen";
import { PublicationExtras } from "./(app)/reports/PublicationBody";
import { WatchlistTable } from "./(app)/runs/[rid]/review/WatchlistTable";
import { OutagesPanel, SeriesPanel } from "./(app)/projects/[pid]/actuals/Series";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));
vi.mock("../lib/polling", () => ({ POLL_INTERVAL_MS: 20 }));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetRuns();
  resetNavigation(`/runs/${RID_R2}/findings`);
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

const idOf = (key: string) => listFindings(RID_R2, { input_set_id: null, type: null, state: null }).find((r) => r.item_key === key)!.id;

describe("item names on the watchlist", () => {
  const w = { finding_id: "f1", reason: "caution: MARGIN_BELOW_THRESHOLD", title: "xref:7.1(d)", verdict: "caution" as const, recheck_date: null };

  it("names a cross-reference row by its clause in the review table", () => {
    render(<WatchlistTable items={[w]} />);
    expect(screen.getByText("교차참조 확인 7.1(d)")).toBeTruthy();
    expect(document.body.textContent).not.toContain("xref:");
  });

  it("names it the same way in the issued package", () => {
    const pub = { watchlist: [w], questionnaire: [], review_comment: null, market: [] } as unknown as Parameters<typeof PublicationExtras>[0]["pub"];
    render(<PublicationExtras pub={pub} />);
    expect(screen.getByText("교차참조 확인 7.1(d)")).toBeTruthy();
    expect(document.body.textContent).not.toContain("xref:");
  });
});

describe("calc record table", () => {
  it("has no unit column when no input carries a unit", async () => {
    const detail = findingDetail(idOf("availability"))!;
    const bare = (c: NonNullable<typeof detail.calcs>[number]) => ({ ...c, inputs: c.inputs.map((i) => ({ ...i, unit: null })) });
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json({ ...detail, calcs: (detail.calcs ?? []).map(bare), compliance: detail.compliance ? { ...detail.compliance, calc: detail.compliance.calc ? bare(detail.compliance.calc) : null } : null })));
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf("availability")} />));
    const tables = await screen.findAllByRole("table", { name: L.findings.calc_inputs });
    for (const table of tables) {
      expect(within(table).queryByText(L.findings.input_unit)).toBeNull();
      expect(within(table).getByText(L.findings.input_value)).toBeTruthy();
    }
  });

  it("keeps the unit column when an input has a unit", async () => {
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={idOf("availability")} />));
    const tables = await screen.findAllByRole("table", { name: L.findings.calc_inputs });
    expect(within(tables[0]!).getByText(L.findings.input_unit)).toBeTruthy();
  });
});

describe("a COD delay without the delay record", () => {
  it("shows the actual value with its day unit", async () => {
    const fid = idOf("commercial_operation_date");
    const detail = findingDetail(fid)!;
    server.use(http.get(`${MOCK_API_BASE}/v1/findings/:fid`, () => HttpResponse.json({ ...detail, calcs: [], compliance: { ...detail.compliance, calc: null } })));
    render(wrap(<FindingDetailScreen rid={RID_R2} fid={fid} />));
    const card = (await screen.findByRole("region", { name: L.findings.compare_title })) as HTMLElement;
    expect(card.textContent).toContain("152일");
    expect(card.textContent).not.toMatch(/152(?!일)/);
  });
});

describe("actuals numbers", () => {
  it("groups the digits of points and outage energy", () => {
    const point = { metric: "actual_generation", ts: "2030-04-01T00:00:00Z", value: "823480.5", unit: "MWh", flags: {} };
    render(<SeriesPanel series={[point] as never} />);
    expect(screen.getByText("823,480.5 MWh")).toBeTruthy();
    cleanup();
    const outage = { id: "o1", outage_id: "OUT-1", start_ts: "2030-04-01T00:00:00Z", end_ts: "2030-04-02T00:00:00Z", energy_mwh: "98200.5" };
    render(<OutagesPanel outages={[outage] as never} />);
    expect(screen.getByText("98,200.5")).toBeTruthy();
  });
});
