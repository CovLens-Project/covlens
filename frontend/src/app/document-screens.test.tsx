import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_USERS, errorBody } from "../mocks/handlers";
import { DID_ACTUALS, DID_CONTRACT, DID_FAILED, DID_MODEL, PID_VL, VID_CONTRACT, VID_CONTRACT_V1, VID_FAILED } from "../mocks/data";
import { currentPath, resetNavigation } from "../mocks/navigation";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { DocumentDetailScreen } from "./(app)/projects/[pid]/documents/[did]/DocumentDetailScreen";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));
vi.mock("../lib/polling", () => ({ POLL_INTERVAL_MS: 20 }));

const L = LABELS_KO;
const D = L.documents;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

function open(did: string, query = "") {
  resetNavigation(`/projects/${PID_VL}/documents/${did}${query}`);
  return render(wrap(<DocumentDetailScreen pid={PID_VL} did={did} />));
}

type Seen = { method: string; path: string; search: string; body: unknown };
// Records what the screen sent; the real mock handler still answers.
function record(): Seen[] {
  const seen: Seen[] = [];
  server.events.on("request:start", ({ request }) => {
    const url = new URL(request.url);
    const method = request.method;
    if (method === "GET" && !url.pathname.endsWith("/compare")) return;
    void request
      .clone()
      .text()
      .then((text) => seen.push({ method, path: url.pathname, search: url.search, body: text === "" ? undefined : (JSON.parse(text) as unknown) }));
  });
  return seen;
}

beforeEach(() => {
  setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
});
afterEach(() => {
  server.events.removeAllListeners();
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

describe("version compare", () => {
  it("asks for older -> current and shows counts with before/after excerpts", async () => {
    const seen = record();
    open(DID_CONTRACT);
    fireEvent.click(await screen.findByRole("button", { name: D.compare_button }));
    const dialog = await screen.findByRole("dialog");
    expect((await within(dialog).findByTestId("diff-counts")).textContent).toBe("추가 2 · 삭제 1 · 변경 1 · 동일 1");
    const q = seen.find((s) => s.path.endsWith("/compare"))!.search;
    expect(new URLSearchParams(q).get("from")).toBe(VID_CONTRACT_V1);
    expect(new URLSearchParams(q).get("to")).toBe(VID_CONTRACT);
    const changed = dialog.querySelector('[data-diff="changed"] [data-clause="A"]') as HTMLElement;
    expect(within(changed).getByText(/is 85%/)).toBeTruthy();
    expect(within(changed).getByText(/is 87%/)).toBeTruthy();
    expect(dialog.querySelector('[data-diff="removed"] [data-clause="E"]')).toBeTruthy();
    expect(dialog.querySelector('[data-diff="added"] [data-clause="C"]')).toBeTruthy();
    expect(document.body.textContent).not.toContain("모의");
  });

  it("does not ask when the same version is picked on both sides", async () => {
    open(DID_CONTRACT);
    fireEvent.click(await screen.findByRole("button", { name: D.compare_button }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByTestId("diff-counts");
    const [from] = within(dialog).getAllByRole("combobox");
    fireEvent.change(from!, { target: { value: VID_CONTRACT } });
    expect(within(dialog).getByText(D.compare_same_pick)).toBeTruthy();
    expect(within(dialog).queryByTestId("diff-counts")).toBeNull();
  });

  it("maps VERSION_NOT_IN_DOCUMENT to its label", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/documents/:did/compare`, () => HttpResponse.json(errorBody("VERSION_NOT_IN_DOCUMENT", "x"), { status: 422 })));
    open(DID_CONTRACT);
    fireEvent.click(await screen.findByRole("button", { name: D.compare_button }));
    expect((await within(await screen.findByRole("dialog")).findByRole("alert")).textContent).toBe(L.api_error.VERSION_NOT_IN_DOCUMENT);
  });

  it("hides the compare button for a document with one version", async () => {
    open(DID_MODEL);
    await screen.findByRole("button", { name: D.edit_button });
    expect(screen.queryByRole("button", { name: D.compare_button })).toBeNull();
  });
});

describe("edit", () => {
  it("sends only the changed fields to the document and the version, then refreshes the page", async () => {
    const seen = record();
    open(DID_CONTRACT);
    fireEvent.click(await screen.findByRole("button", { name: D.edit_button }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(D.f_title), { target: { value: "VL_조건서_개정.pdf" } });
    fireEvent.change(within(dialog).getByLabelText(D.f_valid_to), { target: { value: "2030-12-31" } });
    fireEvent.change(within(dialog).getByLabelText(D.f_note), { target: { value: "교정본" } });
    fireEvent.click(within(dialog).getByRole("button", { name: D.save }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(seen.find((s) => s.method === "PATCH" && s.path === `/v1/documents/${DID_CONTRACT}`)?.body).toEqual({ title: "VL_조건서_개정.pdf" });
    expect(seen.find((s) => s.method === "PATCH" && s.path === `/v1/document-versions/${VID_CONTRACT}`)?.body).toEqual({ valid_to: "2030-12-31", note: "교정본" });
    expect(await screen.findByText(/VL_조건서_개정\.pdf/)).toBeTruthy();
  });

  it("shows the 422 label for an invalid validity period and keeps the dialog open", async () => {
    open(DID_CONTRACT);
    fireEvent.click(await screen.findByRole("button", { name: D.edit_button }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(D.f_valid_to), { target: { value: "2020-01-01" } });
    fireEvent.click(within(dialog).getByRole("button", { name: D.save }));
    expect((await within(dialog).findByRole("alert")).textContent).toBe(L.api_error.INVALID_VALIDITY_PERIOD);
  });

  it("blocks saving an empty title and shows FIELD_NOT_NULLABLE from the server", async () => {
    open(DID_CONTRACT);
    fireEvent.click(await screen.findByRole("button", { name: D.edit_button }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(D.f_title), { target: { value: " " } });
    expect((within(dialog).getByRole("button", { name: D.save }) as HTMLButtonElement).disabled).toBe(true);
    server.use(http.patch(`${MOCK_API_BASE}/v1/documents/:did`, () => HttpResponse.json(errorBody("FIELD_NOT_NULLABLE", "x"), { status: 422 })));
    fireEvent.change(within(dialog).getByLabelText(D.f_title), { target: { value: "x" } });
    fireEvent.click(within(dialog).getByRole("button", { name: D.save }));
    expect((await within(dialog).findByRole("alert")).textContent).toBe(L.api_error.FIELD_NOT_NULLABLE);
  });

  it("offers no edit, delete or retry buttons to a non-operator", async () => {
    clearSession();
    open(DID_FAILED);
    await screen.findByText(/text extraction failed/);
    expect(screen.queryByRole("button", { name: D.edit_button })).toBeNull();
    expect(screen.queryByRole("button", { name: D.delete_button })).toBeNull();
    expect(screen.queryByRole("button", { name: D.retry_ingest })).toBeNull();
  });
});

describe("retry processing", () => {
  it("posts ingest:retry, then the status leaves failed and polling runs it to done", async () => {
    const seen = record();
    open(DID_FAILED);
    expect(await screen.findByText(/text extraction failed/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: D.retry_ingest }));
    await waitFor(() => expect(screen.queryByText(/text extraction failed/)).toBeNull());
    expect(seen.some((s) => s.method === "POST" && s.path === `/v1/document-versions/${VID_FAILED}/ingest:retry`)).toBe(true);
    await waitFor(() => expect(screen.getAllByText(new RegExp(L.ingest_status.done)).length).toBeGreaterThan(0));
    expect(screen.queryByRole("button", { name: D.retry_ingest })).toBeNull();
  });

  it("maps INGEST_NOT_FAILED to its label", async () => {
    server.use(http.post(`${MOCK_API_BASE}/v1/document-versions/:vid/ingest\\:retry`, () => HttpResponse.json(errorBody("INGEST_NOT_FAILED", "x"), { status: 409 })));
    open(DID_FAILED);
    fireEvent.click(await screen.findByRole("button", { name: D.retry_ingest }));
    expect(await screen.findByText(L.api_error.INGEST_NOT_FAILED)).toBeTruthy();
  });
});

describe("delete version", () => {
  it("deletes a version that is not the last one and stays on the document", async () => {
    const seen = record();
    open(DID_CONTRACT, `?version=${VID_CONTRACT_V1}`);
    fireEvent.click(await screen.findByRole("button", { name: D.delete_button }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByText(D.delete_last)).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: D.delete_confirm }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(seen.some((s) => s.method === "DELETE" && s.path === `/v1/document-versions/${VID_CONTRACT_V1}`)).toBe(true);
    await waitFor(() => expect(screen.queryByRole("button", { name: "v1" })).toBeNull());
    expect(screen.getByRole("button", { name: "v2" })).toBeTruthy();
    expect(currentPath()).toBe(`/projects/${PID_VL}/documents/${DID_CONTRACT}`);
  });

  it("warns about the last version and returns to the document list after deleting it", async () => {
    open(DID_ACTUALS);
    fireEvent.click(await screen.findByRole("button", { name: D.delete_button }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(D.delete_last)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: D.delete_confirm }));
    await waitFor(() => expect(currentPath()).toBe(`/projects/${PID_VL}/documents`));
  });

  it("explains VERSION_PINNED, VERSION_IN_USE and VERSION_INGESTING", async () => {
    // The mock pins the newest contract version and maps the model workbook; ingesting is forced.
    open(DID_CONTRACT);
    fireEvent.click(await screen.findByRole("button", { name: D.delete_button }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: D.delete_confirm }));
    expect((await within(screen.getByRole("dialog")).findByRole("alert")).textContent).toBe(L.api_error.VERSION_PINNED);
    cleanup();

    open(DID_MODEL);
    fireEvent.click(await screen.findByRole("button", { name: D.delete_button }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: D.delete_confirm }));
    expect((await within(screen.getByRole("dialog")).findByRole("alert")).textContent).toBe(L.api_error.VERSION_IN_USE);
    cleanup();

    server.use(http.delete(`${MOCK_API_BASE}/v1/document-versions/:vid`, () => HttpResponse.json(errorBody("VERSION_INGESTING", "x"), { status: 409 })));
    open(DID_ACTUALS);
    fireEvent.click(await screen.findByRole("button", { name: D.delete_button }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: D.delete_confirm }));
    expect((await within(screen.getByRole("dialog")).findByRole("alert")).textContent).toBe(L.api_error.VERSION_INGESTING);
  });
});

describe("translation request", () => {
  const clauseD = () => document.querySelector('[data-clause="D"]') as HTMLElement;

  it("accepts a request for a failed clause and shows it as translating", async () => {
    const seen = record();
    open(DID_CONTRACT, "?view=ko");
    await screen.findByText(/Mock clause D/);
    fireEvent.click(within(clauseD()).getByRole("button", { name: L.clause_view.retry_translation }));
    expect(await within(clauseD()).findByText(L.clause_view.translating)).toBeTruthy();
    expect(within(clauseD()).queryByRole("button", { name: L.clause_view.retry_translation })).toBeNull();
    expect(seen.some((s) => s.method === "POST" && s.path.endsWith("/translation"))).toBe(true);
    // check_failed clause B is retryable too; the done clause A has no button.
    const b = document.querySelector('[data-clause="B"]') as HTMLElement;
    expect(within(b).getByRole("button", { name: L.clause_view.retry_translation })).toBeTruthy();
    const a = document.querySelector('[data-clause="A"]') as HTMLElement;
    expect(within(a).queryByRole("button", { name: L.clause_view.retry_translation })).toBeNull();
  });

  it("maps TRANSLATION_ALREADY_QUEUED when asked again after a reload", async () => {
    open(DID_CONTRACT, "?view=ko");
    await screen.findByText(/Mock clause D/);
    fireEvent.click(within(clauseD()).getByRole("button", { name: L.clause_view.retry_translation }));
    await within(clauseD()).findByText(L.clause_view.translating);
    cleanup();
    open(DID_CONTRACT, "?view=ko");
    await screen.findByText(/Mock clause D/);
    fireEvent.click(within(clauseD()).getByRole("button", { name: L.clause_view.retry_translation }));
    expect(await within(clauseD()).findByText(L.api_error.TRANSLATION_ALREADY_QUEUED)).toBeTruthy();
  });

  it("maps TRANSLATION_NOT_RETRYABLE", async () => {
    server.use(http.post(`${MOCK_API_BASE}/v1/clauses/:cid/translation`, () => HttpResponse.json(errorBody("TRANSLATION_NOT_RETRYABLE", "x"), { status: 409 })));
    open(DID_CONTRACT, "?view=ko");
    await screen.findByText(/Mock clause D/);
    fireEvent.click(within(clauseD()).getByRole("button", { name: L.clause_view.retry_translation }));
    expect(await within(clauseD()).findByText(L.api_error.TRANSLATION_NOT_RETRYABLE)).toBeTruthy();
  });
});
