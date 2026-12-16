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

describe("mock mode", () => {
  it("does not show the accounts when mocking is off", async () => {
    render(wrap(<LoginPage />));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(LABELS_KO.mock_mode.accounts_title)).toBeNull();
    expect(screen.queryByText(MOCK_USERS.operator.email)).toBeNull();
  });

  it("shows the accounts from MOCK_USERS on the login screen when enabled", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCKING", "enabled");
    render(wrap(<LoginPage />));
    expect(await screen.findByText(MOCK_USERS.operator.email)).toBeTruthy();
    expect(screen.getByText(MOCK_USERS.reviewer.email)).toBeTruthy();
    expect(screen.getByText(new RegExp(MOCK_PASSWORD))).toBeTruthy();
  });

  // Screens carry no mock wording, even in mock mode; the mock state lives only in the data.
  it("puts no mock wording in the app shell when enabled", () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCKING", "enabled");
    const { container } = render(<AppShell>x</AppShell>);
    expect(container.textContent).not.toMatch(/모의/);
  });
});
