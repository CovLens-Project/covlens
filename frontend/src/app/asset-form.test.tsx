import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_USERS, resetMockState } from "../mocks/handlers";
import { PID_VL } from "../mocks/data";
import { currentPath, currentQuery, resetNavigation } from "../mocks/navigation";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { ProjectList } from "./(app)/projects/ProjectList";
import { ProjectOverview } from "./(app)/projects/[pid]/ProjectOverview";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));

const L = LABELS_KO;
const F = L.asset_form;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const input = (label: string) => screen.getByLabelText(new RegExp(`^${escape(label)}`));

beforeEach(() => {
  resetMockState();
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
});

describe("asset form", () => {
  it("opens from ?new=1, needs the required fields and goes to the new asset's documents", async () => {
    resetNavigation("/projects?new=1");
    render(wrap(<ProjectList />));
    expect(await screen.findByRole("dialog", { name: F.title_new })).toBeTruthy();
    const save = screen.getByRole("button", { name: F.save_new }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(input(F.name), { target: { value: "North Wind" } });
    fireEvent.change(input(F.code), { target: { value: "NW-001" } });
    fireEvent.change(input(F.strategy), { target: { value: "renewables" } });
    fireEvent.change(input(F.country), { target: { value: "GB" } });
    fireEvent.change(input(F.asset_type), { target: { value: "solar" } });
    fireEvent.change(input(F.capacity), { target: { value: "50" } });
    fireEvent.change(input(F.timezone), { target: { value: "Europe/London" } });
    fireEvent.change(input(F.language), { target: { value: "en" } });
    fireEvent.change(input(F.owner), { target: { value: "김운용" } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(currentPath()).toMatch(/^\/projects\/10000000-0000-4000-8000-0000000b0001\/documents$/));
  });

  it("shows the server error when the code is already used", async () => {
    resetNavigation("/projects?new=1");
    render(wrap(<ProjectList />));
    await screen.findByRole("dialog");
    for (const [label, value] of [
      [F.name, "Dup"],
      [F.code, "VL-001"],
      [F.strategy, "grid_infra"],
      [F.country, "GB"],
      [F.asset_type, "solar"],
      [F.capacity, "1"],
      [F.timezone, "Europe/London"],
      [F.language, "en"],
      [F.owner, "김운용"],
    ] as const) {
      fireEvent.change(input(label), { target: { value } });
    }
    fireEvent.click(screen.getByRole("button", { name: F.save_new }));
    expect((await screen.findByRole("alert")).textContent).toBe("이미 쓰는 자산코드입니다.");
  });

  it("closes the registration form by dropping ?new=1", async () => {
    resetNavigation("/projects?new=1");
    render(wrap(<ProjectList />));
    await screen.findByRole("dialog");
    fireEvent.click(screen.getByRole("button", { name: F.close }));
    expect(currentQuery()).toBe("");
  });

  it("edits settings from the asset header with the code locked", async () => {
    resetNavigation(`/projects/${PID_VL}`);
    render(wrap(<ProjectOverview pid={PID_VL} />));
    const open = await screen.findByRole("button", { name: L.projects.settings });
    await waitFor(() => expect((open as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(open);
    expect(await screen.findByRole("dialog", { name: F.title_edit })).toBeTruthy();
    expect((input(F.code) as HTMLInputElement).readOnly).toBe(true);
    expect((input(F.name) as HTMLInputElement).value).toBe("Viking Link");
    expect(screen.getByRole("button", { name: F.archive })).toBeTruthy();
  });
});
