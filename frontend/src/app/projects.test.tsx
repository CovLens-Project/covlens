import { LABELS_KO } from "@covlens/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MOCK_API_BASE, MOCK_S3_BASE, MOCK_USERS, errorBody } from "../mocks/handlers";
import {
  DID_CONTRACT,
  DID_FAILED,
  PID_VL,
  VID_CONTRACT,
  VID_FAILED,
} from "../mocks/data";
import { currentQuery, resetNavigation } from "../mocks/navigation";
import { server } from "../mocks/server";
import { clearSession, resetAuthForTests, setSession } from "../lib/auth";
import { ProjectList } from "./(app)/projects/ProjectList";
import { ProjectOverview } from "./(app)/projects/[pid]/ProjectOverview";
import { DocumentsScreen } from "./(app)/projects/[pid]/documents/DocumentsScreen";
import { DocumentDetailScreen } from "./(app)/projects/[pid]/documents/[did]/DocumentDetailScreen";
import AppLayout from "./(app)/layout";

vi.mock("next/navigation", async () => await import("../mocks/navigation"));
vi.mock("../lib/polling", () => ({ POLL_INTERVAL_MS: 20 }));

const L = LABELS_KO;

function wrap(ui: React.ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>;
}

function login(role: keyof typeof MOCK_USERS = "operator") {
  setSession({ token: `mock-token-${role}`, user: MOCK_USERS[role] });
}

beforeEach(() => {
  resetNavigation(`/projects/${PID_VL}/documents`);
  login();
});
afterEach(() => {
  cleanup();
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

describe("project list and overview", () => {
  it("lists assets with type, strategy, country, readiness and the latest verdicts", async () => {
    render(wrap(<ProjectList />));
    expect(await screen.findByText("Viking Link")).toBeTruthy();
    expect(screen.getByText("VL-001 · 해저 송전선 · 1.4 GW")).toBeTruthy();
    expect(screen.getByText(L.strategy.grid_infra, { selector: "td" })).toBeTruthy();
    expect(screen.getByText(L.country.MX, { selector: "td" })).toBeTruthy();
    expect(screen.getAllByText(L.readiness.pending, { selector: "td span" })).toHaveLength(2);
    expect(screen.getByText(L.projects.no_verdict)).toBeTruthy();
    expect(document.querySelector('[data-verdict-count="suspected_breach"]')).toBeTruthy();
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
    expect(screen.getByRole("link", { name: "Viking Link" }).getAttribute("href")).toBe(`/projects/${PID_VL}`);
    // Risk order: the asset with a suspected breach comes first.
    const names = screen.getAllByRole("link").map((a) => a.textContent).filter((n) => n === "Viking Link" || n === "AT Solar");
    expect(names).toEqual(["Viking Link", "AT Solar"]);
    expect(screen.getByText((_, el) => el?.tagName === "SPAN" && el.textContent === "전체 2건 중 1-2")).toBeTruthy();
  });

  it("filters by search, header filter and archive state, and sorts by name", async () => {
    render(wrap(<ProjectList />));
    await screen.findByText("Viking Link");
    fireEvent.change(screen.getByLabelText(L.projects.search_label), { target: { value: "멕시코" } });
    expect(screen.queryByText("Viking Link")).toBeNull();
    expect(screen.getByText("AT Solar")).toBeTruthy();
    fireEvent.change(screen.getByLabelText(L.projects.search_label), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText(`${L.projects.col_strategy}로 거르기`), { target: { value: "grid_infra" } });
    expect(screen.queryByText("AT Solar")).toBeNull();
    fireEvent.change(screen.getByLabelText(`${L.projects.col_strategy}로 거르기`), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText(L.projects.sort), { target: { value: "name" } });
    const names = screen.getAllByRole("link").map((a) => a.textContent).filter((n) => n === "Viking Link" || n === "AT Solar");
    expect(names).toEqual(["AT Solar", "Viking Link"]);
    fireEvent.change(screen.getByLabelText(L.projects.archive), { target: { value: "archived" } });
    expect(screen.getByText(L.projects.empty_filtered)).toBeTruthy();
    expect(screen.getByText(L.projects.empty_filtered_hint)).toBeTruthy();
  });

  it("shows the empty text for an empty list and the ApiError message on failure", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/projects`, () => HttpResponse.json({ items: [], total: 0 })));
    render(wrap(<ProjectList />));
    expect(await screen.findByText(L.projects.empty)).toBeTruthy();
    cleanup();
    server.use(http.get(`${MOCK_API_BASE}/v1/projects`, () => HttpResponse.json(errorBody("BOOM", "server exploded"), { status: 500 })));
    render(wrap(<ProjectList />));
    expect((await screen.findByRole("alert")).textContent).toBe(L.api_status["5xx"]);
  });

  it("lists the asset's recent checks with a per-period verdict summary and links every tab", async () => {
    render(wrap(<ProjectOverview pid={PID_VL} />));
    expect(await screen.findByText(L.projects.now_checking)).toBeTruthy();
    await screen.findByText(L.projects.other_periods);
    // The run number is not shown; the current check is the card, the other periods are rows of the same block.
    expect(screen.queryByText(/VL-001-R\d/)).toBeNull();
    const hero = document.querySelector('[data-run="VL-001-R2"]') as HTMLElement;
    expect(within(hero).getByText(L.projects.now_checking)).toBeTruthy();
    const rows = [...document.querySelectorAll("ol [data-run]")] as HTMLElement[];
    expect(rows.map((r) => r.getAttribute("data-run"))).not.toContain("VL-001-R2");
    const other = rows[0]!;
    // Pills carry the server's counts for the verdicts that exist, and every row opens its check.
    const pills = [...other.querySelectorAll("[data-verdict]")].map((e) => e.textContent);
    expect(pills.length).toBeGreaterThan(0);
    for (const text of pills) expect(text).toMatch(/ \d+$/);
    expect(within(other).getByRole("link", { name: new RegExp(L.projects.open_other) }).getAttribute("href")).toMatch(/^\/runs\/[0-9a-f-]+\/progress$/);
    expect(screen.getByRole("link", { name: new RegExp(`^${L.projects.open_findings_short}`) }).getAttribute("href")).toBe("/runs/90000000-0000-4000-8000-0000000000f2/findings");
    for (const [label, path] of [
      [L.projects.tab_documents, "/documents"],
      [L.projects.tab_rules, "/rules"],
      [L.projects.tab_actuals, "/actuals"],
      [L.projects.tab_findings, "/results"],
      [L.projects.tab_history, "/history"],
    ] as const) {
      expect(screen.getByRole("link", { name: new RegExp(`^${label}`) }).getAttribute("href")).toBe(`/projects/${PID_VL}${path}`);
    }
    // Tab tails: documents ready/total and run count.
    expect(screen.getByRole("link", { name: /^문서/ }).textContent).toContain("3/4");
    expect(screen.getByRole("link", { name: /^이력·보고서/ }).textContent).toContain("실행 2");
  });
});

describe("documents tab", () => {
  it("shows the extraction call-out, folder status cards and the contract reader on all folders", async () => {
    render(wrap(<DocumentsScreen pid={PID_VL} />));
    expect(await screen.findByText(L.documents.status_title)).toBeTruthy();
    await screen.findByText("VL_누락증빙.pdf");
    expect(screen.getByRole("link", { name: /AI 계약 조건 추출/ }).getAttribute("href")).toBe(`/projects/${PID_VL}/rules`);
    const tech = document.querySelector('[data-folder="기술실사"]') as HTMLElement;
    expect(within(tech).getByText("VL_누락증빙.pdf")).toBeTruthy();
    expect(screen.getByText(L.documents.read_title)).toBeTruthy();
    expect(screen.getByRole("link", { name: L.documents.view }).getAttribute("href")).toBe(`/projects/${PID_VL}/documents/${DID_CONTRACT}`);
  });

  it("changes the URL and the list when a folder is picked", async () => {
    render(wrap(<DocumentsScreen pid={PID_VL} />));
    expect(await screen.findByText("VL_모델.xlsx")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /재무모델/ }));
    expect(await screen.findByText("VL_모델.xlsx")).toBeTruthy();
    await waitFor(() => expect(screen.queryByText("VL_조건서.pdf")).toBeNull());
    expect(currentQuery()).toBe("folder=%EC%9E%AC%EB%AC%B4%EB%AA%A8%EB%8D%B8");
  });

  it("filters by search term through the URL", async () => {
    resetNavigation(`/projects/${PID_VL}/documents?folder=%EC%9A%B4%EC%98%81%EC%8B%A4%EC%A0%81`);
    render(wrap(<DocumentsScreen pid={PID_VL} />));
    await screen.findByRole("searchbox", { name: L.documents.search_label });
    fireEvent.change(screen.getByRole("searchbox", { name: L.documents.search_label }), { target: { value: "운영기록" } });
    fireEvent.click(screen.getByRole("button", { name: L.documents.search_button }));
    expect(await screen.findByText("VL_운영기록.csv")).toBeTruthy();
    expect(currentQuery()).toContain("q=");
  });

  it("shows role, ingest status and no mock badge per document in a folder", async () => {
    resetNavigation(`/projects/${PID_VL}/documents?folder=%EA%B8%B0%EC%88%A0%EC%8B%A4%EC%82%AC`);
    render(wrap(<DocumentsScreen pid={PID_VL} />));
    const row = (await screen.findByText("VL_누락증빙.pdf")).closest("[data-doc]") as HTMLElement;
    expect(row.querySelector('[data-flag="mock"]')).toBeNull();
    expect(within(row).getByText(L.ingest_status.failed)).toBeTruthy();
    expect(within(row).getByText(L.document_role.reference)).toBeTruthy();
  });

  it("shows the upload button to operators and reviewers, not when signed out of the hierarchy", async () => {
    render(wrap(<DocumentsScreen pid={PID_VL} />));
    expect(await screen.findByRole("button", { name: L.documents.upload_button })).toBeTruthy();
    cleanup();
    clearSession();
    login("reviewer");
    render(wrap(<DocumentsScreen pid={PID_VL} />));
    expect(await screen.findByRole("button", { name: L.documents.upload_button })).toBeTruthy();
    cleanup();
    clearSession();
    render(wrap(<DocumentsScreen pid={PID_VL} />));
    await screen.findByText("VL_모델.xlsx");
    expect(screen.queryByRole("button", { name: L.documents.upload_button })).toBeNull();
  });

  it("sends a signed-out visitor to the login screen (G-02 guard)", async () => {
    clearSession();
    const replace = vi.spyOn((await import("../mocks/navigation")).router, "replace");
    render(wrap(<AppLayout>x</AppLayout>));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
  });
});

async function openUpload() {
  render(wrap(<DocumentsScreen pid={PID_VL} />));
  fireEvent.click(await screen.findByRole("button", { name: L.documents.upload_button }));
}

const field = (label: string) => new RegExp(`^${label.replace(/[()]/g, "\\$&")}`);

function fillForm(over: { title?: string } = {}) {
  const file = new File(["mock"], "MOCK_upload.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText(L.upload.pick_file), { target: { files: [file] } });
  fireEvent.change(screen.getByLabelText(field(L.upload.folder)), { target: { value: "contract_regulatory" } });
  fireEvent.change(screen.getByLabelText(field(L.upload.role)), { target: { value: "contract" } });
  fireEvent.change(screen.getByLabelText(field(L.upload.doc_title)), { target: { value: over.title ?? "모의 업로드 문서" } });
  fireEvent.change(screen.getByLabelText(field(L.upload.version_label)), { target: { value: "v2" } });
}

const submitButton = () => screen.getByRole("button", { name: L.upload.submit }) as HTMLButtonElement;

describe("upload", () => {
  it("disables submit until every required field is filled", async () => {
    await openUpload();
    expect(submitButton().disabled).toBe(true);
    fillForm();
    expect(submitButton().disabled).toBe(false);
    fireEvent.change(screen.getByLabelText(field(L.upload.doc_title)), { target: { value: "  " } });
    expect(submitButton().disabled).toBe(true);
  });

  it("offers folders by their Korean names, fills one from the role, and lets a new one be typed", async () => {
    await openUpload();
    const folder = screen.getByLabelText(field(L.upload.folder)) as HTMLSelectElement;
    const names = Array.from(folder.options).map((o) => o.textContent);
    expect(names).toContain(L.documents.folder_name_contract_regulatory);
    expect(names.some((n) => /contract_regulatory|financial_model/.test(n ?? ""))).toBe(false);
    fireEvent.change(screen.getByLabelText(field(L.upload.role)), { target: { value: "actuals" } });
    expect(folder.value).toBe("operating_actuals");
    fireEvent.change(folder, { target: { value: "__new__" } });
    fireEvent.change(screen.getByLabelText(L.upload.folder_new_name), { target: { value: "현장 사진" } });
    expect((screen.getByLabelText(L.upload.folder_new_name) as HTMLInputElement).value).toBe("현장 사진");
  });

  it("uploads: signed PUT with the given headers, register, then polls until done", async () => {
    const seen: { putHeaders?: Record<string, string>; body?: Record<string, unknown> } = {};
    server.use(
      http.put(`${MOCK_S3_BASE}/covlens/uploads/:name`, ({ request }) => {
        seen.putHeaders = { type: request.headers.get("content-type") ?? "", meta: request.headers.get("x-amz-meta-mock") ?? "" };
        return new HttpResponse(null, { status: 200 });
      }),
    );
    await openUpload();
    fillForm();
    fireEvent.click(submitButton());
    expect(await screen.findByText(L.upload.step_done)).toBeTruthy();
    expect(seen.putHeaders).toEqual({ type: "application/pdf", meta: "1" });
  });

  it("shows a PUT failure and lets the user retry", async () => {
    server.use(http.put(`${MOCK_S3_BASE}/covlens/uploads/:name`, () => new HttpResponse(null, { status: 403 })));
    await openUpload();
    fillForm();
    fireEvent.click(submitButton());
    expect((await screen.findByRole("alert")).textContent).toContain(L.upload.err_put);
    expect(submitButton().disabled).toBe(false);
  });

  it("shows the server's 422 message on register", async () => {
    server.use(
      http.post(`${MOCK_API_BASE}/v1/projects/:pid/documents`, () =>
        HttpResponse.json(errorBody("VALIDATION_ERROR", "version label already exists"), { status: 422 }),
      ),
    );
    await openUpload();
    fillForm();
    fireEvent.click(submitButton());
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(L.upload.err_register);
    expect(alert.textContent).toContain(L.api_status["422"]);
  });

  it("shows the ingest failure messages when processing fails", async () => {
    server.use(
      http.get(`${MOCK_API_BASE}/v1/documents/:did`, ({ params }) => {
        const vid = "80000000-0000-4000-8000-000000000001";
        const v = {
          id: vid, document_id: String(params.did), version_label: "v2", valid_from: null, valid_to: null, language: "en",
          is_mock: false, redistributable: false, sha256: "2".repeat(64), size: 1, mime: "application/pdf",
          ingest_status: "failed", text_extractable: false, note: null, created_at: "2030-01-03T00:00:00Z",
        } as const;
        return HttpResponse.json({
          id: String(params.did), project_id: PID_VL, role: "contract", folder: "계약·규제", title: "t", is_mock: false,
          versions: [v], latest_version: v, ingest_failures: [{ version_id: vid, message: "mock parse error", attempts: 3 }],
        });
      }),
    );
    await openUpload();
    fillForm();
    fireEvent.click(submitButton());
    const alert = await screen.findByText(/mock parse error/);
    expect(alert.closest("[role=alert]")?.textContent).toContain(L.upload.err_ingest);
  });
});

describe("document detail", () => {
  const open = (query = "") => {
    resetNavigation(`/projects/${PID_VL}/documents/${DID_CONTRACT}${query}`);
    return render(wrap(<DocumentDetailScreen pid={PID_VL} did={DID_CONTRACT} />));
  };

  it("switches between source, Korean and side-by-side views through the URL", async () => {
    open("?view=source");
    expect(await screen.findByText(/minimum availability for the quarter/)).toBeTruthy();
    expect(screen.queryByText(/조건 A에서/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: L.clause_view.view_ko }));
    expect(await screen.findByText(/조건 A에서/)).toBeTruthy();
    expect(currentQuery()).toContain("view=ko");
    expect(screen.queryByText(/minimum availability for the quarter/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: L.clause_view.view_both }));
    expect(await screen.findByText(/minimum availability for the quarter/)).toBeTruthy();
    expect(screen.getByText(/조건 A에서/)).toBeTruthy();
    expect(currentQuery()).toContain("view=both");
  });

  it("always marks Korean text as machine translation", async () => {
    open("?view=ko");
    await screen.findByText(/조건 A에서/);
    expect(screen.getAllByText(`[${L.clause_view.machine_translation}]`).length).toBeGreaterThanOrEqual(2);
  });

  it("shows pending, check_failed (with notes) and failed translation states, falling back to the source", async () => {
    open("?view=ko");
    await screen.findByText(/조건 A에서/);
    const b = document.querySelector('[data-clause="B"]')!;
    expect(within(b as HTMLElement).getByText(L.translation_status.check_failed)).toBeTruthy();
    expect(within(b as HTMLElement).getByText("number mismatch between the source and the translation")).toBeTruthy();
    const c = document.querySelector('[data-clause="C"]') as HTMLElement;
    expect(within(c).getByText(L.translation_status.pending)).toBeTruthy();
    expect(within(c).getByText(L.clause_view.no_translation)).toBeTruthy();
    expect(within(c).getByText(/La disponibilidad mínima/)).toBeTruthy();
    const dd = document.querySelector('[data-clause="D"]') as HTMLElement;
    expect(within(dd).getByText(L.translation_status.failed)).toBeTruthy();
  });

  it("shows the human-check flag, broken and mismatch refs, mock badge and no download link", async () => {
    open();
    await screen.findByText(/Clause 7.1/);
    const b = document.querySelector('[data-clause="B"]') as HTMLElement;
    expect(within(b).getByText(L.flag.human_check)).toBeTruthy();
    expect(within(b).getByText(new RegExp(L.clause_view.ref_broken))).toBeTruthy();
    const c = document.querySelector('[data-clause="C"]') as HTMLElement;
    expect(within(c).getByText(new RegExp(L.clause_view.ref_mismatch))).toBeTruthy();
    expect(document.querySelector('[data-flag="mock"]')).toBeNull();
    const source = screen.getByRole("link", { name: L.documents.source_link });
    expect(source.getAttribute("target")).toBe("_blank");
    expect(document.querySelector("a[download]")).toBeNull();
  });

  it("overlays the evidence boxes on the page image of a redistributable document", async () => {
    open();
    await screen.findByText(/Clause 4.2/);
    fireEvent.click(screen.getAllByRole("button", { name: /1쪽 그림/ })[0]!);
    expect(await screen.findByAltText("1쪽 그림")).toBeTruthy();
    expect(screen.getAllByTestId("bbox").length).toBe(1);
  });

  it("shows the notice instead of a page image when the API answers 403", async () => {
    server.use(
      http.get(`${MOCK_API_BASE}/v1/document-versions/${VID_CONTRACT}/pages/:n`, () =>
        HttpResponse.json(errorBody("FORBIDDEN", "no images"), { status: 403 }),
      ),
    );
    open();
    await screen.findByText(/Clause 4.2/);
    fireEvent.click(screen.getAllByRole("button", { name: /1쪽 그림/ })[0]!);
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("link", { name: L.documents.source_link })).toBeTruthy();
    expect(within(dialog).queryByRole("img")).toBeNull();
    expect(within(dialog).queryByText(new RegExp(L.clause_view.not_redistributable))).toBeNull();
  });

  it("offers no page button for a non-redistributable version and shows the failure", async () => {
    resetNavigation(`/projects/${PID_VL}/documents/${DID_FAILED}`);
    render(wrap(<DocumentDetailScreen pid={PID_VL} did={DID_FAILED} />));
    expect(await screen.findByText(/text extraction failed/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /쪽 그림/ })).toBeNull();
    expect(VID_FAILED).toBeTruthy();
  });
});
