import { LABELS_KO } from "@covlens/contracts";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppShell } from "../components/ui";
import { MOCK_PASSWORD, MOCK_USERS } from "../mocks/handlers";
import LoginPage from "./(auth)/login/page";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/" }));

const wrap = (ui: React.ReactNode) => <QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>;

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

describe("mock mode markings", () => {
  it("shows neither the banner nor the accounts when mocking is off", async () => {
    render(wrap(<LoginPage />));
    render(<AppShell>x</AppShell>);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(LABELS_KO.mock_mode.banner)).toBeNull();
    expect(screen.queryByText(MOCK_USERS.operator.email)).toBeNull();
  });

  it("shows the banner on the login screen and the accounts from MOCK_USERS when enabled", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCKING", "enabled");
    render(wrap(<LoginPage />));
    expect(screen.getByText(LABELS_KO.mock_mode.banner)).toBeTruthy();
    expect(await screen.findByText(MOCK_USERS.operator.email)).toBeTruthy();
    expect(screen.getByText(MOCK_USERS.reviewer.email)).toBeTruthy();
    expect(screen.getByText(new RegExp(MOCK_PASSWORD))).toBeTruthy();
  });

  it("shows the banner in the app shell when enabled", () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCKING", "enabled");
    render(<AppShell>x</AppShell>);
    expect(screen.getByText(LABELS_KO.mock_mode.banner)).toBeTruthy();
  });
});
