import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_USERS } from "../mocks/handlers";
import { PID_AT, PID_VL } from "../mocks/data";
import { resetNavigation } from "../mocks/navigation";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { QuarterlyScreen } from "./(app)/runs/QuarterlyScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const L = LABELS_KO;
const Q = L.quarterly;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  resetNavigation("/runs");
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
});

const receiveLinks = () => screen.getAllByRole("link", { name: Q.receive });

describe("quarterly checks", () => {
  it("lists due periods with a prefilled intake link and received runs with an open link", async () => {
    render(wrap(<QuarterlyScreen />));
    expect(await screen.findByText("2030 계약연도", { selector: "td" })).toBeTruthy();
    expect(receiveLinks()).toHaveLength(3);
    expect(receiveLinks()[0]?.getAttribute("href")).toBe(`/runs/new?project_id=${PID_AT}&start=2030-01-01&end=2030-12-31`);
    const open = await screen.findAllByRole("link", { name: Q.open });
    expect(open).toHaveLength(2);
    expect(open[0]?.getAttribute("href")).toBe("/runs/90000000-0000-4000-8000-0000000000f2/progress");
    expect(screen.getByRole("link", { name: new RegExp(Q.new) }).getAttribute("href")).toBe("/runs/new");
  });

  it("filters both tables by asset, status and latest-only", async () => {
    render(wrap(<QuarterlyScreen />));
    await screen.findAllByRole("link", { name: Q.open });
    fireEvent.change(screen.getByLabelText(Q.f_asset), { target: { value: PID_VL } });
    expect(receiveLinks()).toHaveLength(2);
    fireEvent.change(screen.getByLabelText(Q.f_status), { target: { value: "not_received" } });
    expect(screen.queryAllByRole("link", { name: Q.open })).toHaveLength(0);
    expect(screen.getByText(Q.received_empty)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(Q.f_status), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText(Q.f_latest), { target: { value: "1" } });
    expect(screen.getAllByRole("link", { name: Q.open })).toHaveLength(1);
  });
});
