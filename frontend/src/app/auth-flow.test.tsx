import { LABELS_KO } from "@covlens/contracts";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_PASSWORD, MOCK_USERS } from "../mocks/handlers";
import { api } from "../lib/api";
import { clearSession, getSession, resetAuthForTests, setSession } from "../lib/auth";
import AppLayout from "./(app)/layout";
import LoginPage from "./(auth)/login/page";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/" }));

const wrap = (ui: React.ReactNode) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>
);

beforeEach(() => {
  router.push.mockReset();
  router.replace.mockReset();
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

function fillAndSubmit(email: string, password: string) {
  fireEvent.change(screen.getByLabelText(LABELS_KO.auth.email), { target: { value: email } });
  fireEvent.change(screen.getByLabelText(LABELS_KO.auth.password), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: LABELS_KO.auth.submit }));
}

describe("login screen", () => {
  it("stores the token in sessionStorage and goes to the dashboard on success", async () => {
    render(wrap(<LoginPage />));
    fillAndSubmit(MOCK_USERS.operator.email, MOCK_PASSWORD);
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/"));
    expect(window.sessionStorage.getItem("covlens.session")).toContain("mock-token-operator");
    expect(getSession()?.user.role).toBe("operator");
  });

  it("shows the error text and stores no token on 401", async () => {
    render(wrap(<LoginPage />));
    fillAndSubmit(MOCK_USERS.operator.email, "wrong");
    expect((await screen.findByRole("alert")).textContent).toBe(LABELS_KO.auth.error_invalid);
    expect(getSession()).toBeNull();
    expect(window.sessionStorage.length).toBe(0);
    expect(router.push).not.toHaveBeenCalled();
  });

  it("disables submit while email or password is empty", () => {
    render(wrap(<LoginPage />));
    const button = screen.getByRole("button", { name: LABELS_KO.auth.submit }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(LABELS_KO.auth.email), { target: { value: "a@b.test" } });
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(LABELS_KO.auth.password), { target: { value: "x" } });
    expect(button.disabled).toBe(false);
  });

  it("has no app shell navigation", () => {
    render(wrap(<LoginPage />));
    expect(screen.queryByRole("navigation")).toBeNull();
  });
});

describe("app layout (guard, menu, logout)", () => {
  const menuNames = () => screen.getAllByRole("link").map((a) => a.textContent);

  it("redirects to /login without a session", async () => {
    render(wrap(<AppLayout>x</AppLayout>));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/login"));
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("operator sees quarterly run but not the review queue", () => {
    setSession({ token: "t", user: MOCK_USERS.operator });
    render(wrap(<AppLayout>x</AppLayout>));
    expect(menuNames()).toContain(LABELS_KO.nav.quarterly_run);
    expect(menuNames()).not.toContain(LABELS_KO.nav.reviews);
    for (const k of ["dashboard", "assets", "history", "reports"] as const) expect(menuNames()).toContain(LABELS_KO.nav[k]);
    expect(screen.getByText(`${MOCK_USERS.operator.display_name} · ${LABELS_KO.role.operator}`)).toBeTruthy();
  });

  it("reviewer sees the review queue but not quarterly run", () => {
    setSession({ token: "t", user: MOCK_USERS.reviewer });
    render(wrap(<AppLayout>x</AppLayout>));
    expect(menuNames()).toContain(LABELS_KO.nav.reviews);
    expect(menuNames()).not.toContain(LABELS_KO.nav.quarterly_run);
  });

  it("menu hrefs are fixed", () => {
    setSession({ token: "t", user: MOCK_USERS.operator });
    render(wrap(<AppLayout>x</AppLayout>));
    const hrefs = screen.getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual(expect.arrayContaining(["/", "/projects", "/runs/new", "/history", "/reports"]));
  });

  it("logout clears token and user and goes to login", async () => {
    setSession({ token: "t", user: MOCK_USERS.operator });
    render(wrap(<AppLayout>x</AppLayout>));
    fireEvent.click(screen.getByRole("button", { name: LABELS_KO.auth.logout }));
    expect(getSession()).toBeNull();
    expect(window.sessionStorage.getItem("covlens.session")).toBeNull();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/login"));
  });

  it("a 401 from a protected API clears the session and sends the user to login", async () => {
    setSession({ token: "expired", user: MOCK_USERS.operator });
    render(wrap(<AppLayout>x</AppLayout>));
    await act(async () => {
      await api.get("/v1/me").catch(() => undefined);
    });
    expect(getSession()).toBeNull();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/login"));
  });
});
