import type { components } from "@covlens/contracts";
import { http, HttpResponse } from "msw";
import { findingDetail, listFindings } from "./findings";
import { createRun, peekRun, previewFor, readRun, resetRuns } from "./runs";
import { CLAUSES, DOCUMENTS, MAPPINGS, PROJECTS, RULES, VID_CONTRACT, projectDetail } from "./data";

type UserOut = components["schemas"]["UserOut"];
type LoginRequest = components["schemas"]["LoginRequest"];
type LoginResponse = components["schemas"]["LoginResponse"];
type ErrorResponse = components["schemas"]["ErrorResponse"];
type UploadRequest = components["schemas"]["UploadRequest"];
type UploadResponse = components["schemas"]["UploadResponse"];
type DocumentRegisterRequest = components["schemas"]["DocumentRegisterRequest"];
type DocumentVersionOut = components["schemas"]["DocumentVersionOut"];
type DocumentDetail = components["schemas"]["DocumentDetail"];
type DocumentOut = components["schemas"]["DocumentOut"];
type ProjectSummary = components["schemas"]["ProjectSummary"];
type ClauseOut = components["schemas"]["ClauseOut"];
type RuleVersionOut = components["schemas"]["RuleVersionOut"];
type MappingOut = components["schemas"]["MappingOut"];
type PageImageResponse = components["schemas"]["PageImageResponse"];
type RunRequest = components["schemas"]["RunRequest"];
type FindingRow = components["schemas"]["FindingRow"];
type ListResponse<T> = { items: T[]; total: number };

// https: Chrome blocks http requests from the https Vercel page as mixed content before the
// service worker can answer them.
export const MOCK_API_BASE = "https://api.test";

export const MOCK_S3_BASE = "https://mock-s3.local";

export const MOCK_PASSWORD = "mock-pass";

export const MOCK_USERS = {
  operator: { id: "00000000-0000-4000-8000-000000000001", email: "operator@mock.test", display_name: "모의 운용역", role: "operator" },
  reviewer: { id: "00000000-0000-4000-8000-000000000002", email: "reviewer@mock.test", display_name: "모의 검토자", role: "reviewer" },
} as const satisfies Record<string, UserOut>;

const tokenFor = (user: UserOut) => `mock-token-${user.role}`;

export function errorBody(code: string, message: string): ErrorResponse {
  return { error: { code, message } };
}

// Documents registered through the mock upload flow; each reports "running" once, then "done".
const registered = new Map<string, { doc: DocumentDetail; reads: number }>();

export function resetMockState(): void {
  registered.clear();
  resetRuns();
}

const notFound = () => HttpResponse.json(errorBody("NOT_FOUND", "not found"), { status: 404 });

function allDocuments(): DocumentDetail[] {
  return [...DOCUMENTS, ...Array.from(registered.values(), (r) => r.doc)];
}

function findVersion(vid: string): DocumentVersionOut | undefined {
  return allDocuments()
    .flatMap((d) => d.versions)
    .find((v) => v.id === vid);
}

export const handlers = [
  http.post(`${MOCK_API_BASE}/v1/auth/login`, async ({ request }) => {
    const body = (await request.json()) as LoginRequest;
    const user = Object.values(MOCK_USERS).find((u) => u.email === body.email);
    if (!user || body.password !== MOCK_PASSWORD) {
      return HttpResponse.json(errorBody("INVALID_CREDENTIALS", "invalid credentials"), { status: 401 });
    }
    const out: LoginResponse = { token: tokenFor(user), user };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/me`, ({ request }) => {
    const user = Object.values(MOCK_USERS).find((u) => request.headers.get("Authorization") === `Bearer ${tokenFor(u)}`);
    if (!user) return HttpResponse.json(errorBody("TOKEN_EXPIRED", "token expired"), { status: 401 });
    const out: UserOut = user;
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/projects`, () => {
    const items: ProjectSummary[] = [...PROJECTS];
    const out: ListResponse<ProjectSummary> = { items, total: items.length };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/projects/:pid`, ({ params }) => {
    const p = PROJECTS.find((x) => x.id === params.pid);
    return p ? HttpResponse.json(projectDetail(p)) : notFound();
  }),
  http.get(`${MOCK_API_BASE}/v1/projects/:pid/documents`, ({ params, request }) => {
    const url = new URL(request.url);
    const folder = url.searchParams.get("folder");
    const q = url.searchParams.get("q")?.toLowerCase();
    const items: DocumentOut[] = allDocuments()
      .filter((d) => d.project_id === params.pid)
      .filter((d) => folder === null || folder === "" || d.folder === folder)
      .filter((d) => q === undefined || q === "" || d.title.toLowerCase().includes(q))
      .map((d): DocumentOut => ({
        id: d.id,
        project_id: d.project_id,
        role: d.role,
        folder: d.folder,
        title: d.title,
        is_mock: d.is_mock,
        source_url: d.source_url,
        latest_version: d.latest_version,
      }));
    const out: ListResponse<DocumentOut> = { items, total: items.length };
    return HttpResponse.json(out);
  }),
  http.post(`${MOCK_API_BASE}/v1/uploads`, async ({ request }) => {
    const body = (await request.json()) as UploadRequest;
    const out: UploadResponse = {
      upload_id: "60000000-0000-4000-8000-000000000001",
      url: `${MOCK_S3_BASE}/covlens/uploads/${encodeURIComponent(body.filename)}`,
      headers: { "Content-Type": body.mime, "x-amz-meta-mock": "1" },
      expires_at: "2030-01-01T00:05:00Z",
    };
    return HttpResponse.json(out, { status: 201 });
  }),
  http.put(`${MOCK_S3_BASE}/covlens/uploads/:name`, () => new HttpResponse(null, { status: 200 })),
  http.post(`${MOCK_API_BASE}/v1/projects/:pid/documents`, async ({ params, request }) => {
    const body = (await request.json()) as DocumentRegisterRequest;
    if (body.title.trim() === "") {
      return HttpResponse.json(errorBody("VALIDATION_ERROR", "title must not be empty"), { status: 422 });
    }
    const did = "70000000-0000-4000-8000-000000000001";
    const version: DocumentVersionOut = {
      id: "80000000-0000-4000-8000-000000000001",
      document_id: did,
      version_label: body.version_label,
      valid_from: body.valid_from ?? null,
      valid_to: body.valid_to ?? null,
      language: body.language,
      is_mock: body.is_mock,
      redistributable: body.redistributable,
      sha256: "1".repeat(64),
      size: 1,
      mime: "application/pdf",
      ingest_status: "queued",
      text_extractable: true,
      note: body.note ?? null,
      created_at: "2030-01-03T00:00:00Z",
    };
    const doc: DocumentDetail = {
      id: did,
      project_id: String(params.pid),
      role: body.role,
      folder: body.folder,
      title: body.title,
      is_mock: body.is_mock,
      source_url: null,
      latest_version: version,
      versions: [version],
      ingest_failures: [],
    };
    registered.set(did, { doc, reads: 0 });
    return HttpResponse.json(version, { status: 201 });
  }),
  http.get(`${MOCK_API_BASE}/v1/documents/:did`, ({ params }) => {
    const reg = registered.get(String(params.did));
    if (reg) {
      reg.reads += 1;
      const status = reg.reads < 2 ? "running" : "done";
      const v = { ...reg.doc.versions[0]!, ingest_status: status } satisfies DocumentVersionOut;
      const out: DocumentDetail = { ...reg.doc, latest_version: v, versions: [v] };
      return HttpResponse.json(out);
    }
    const d = DOCUMENTS.find((x) => x.id === params.did);
    return d ? HttpResponse.json(d) : notFound();
  }),
  http.get(`${MOCK_API_BASE}/v1/document-versions/:vid/clauses`, ({ params, request }) => {
    if (!findVersion(String(params.vid))) return notFound();
    const q = new URL(request.url).searchParams.get("q")?.toLowerCase();
    const items: ClauseOut[] =
      params.vid === VID_CONTRACT
        ? CLAUSES.filter((c) => q === undefined || q === "" || `${c.clause_no} ${c.heading ?? ""} ${c.excerpt}`.toLowerCase().includes(q))
        : [];
    const out: ListResponse<ClauseOut> = { items, total: items.length };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/document-versions/:vid/pages/:n`, ({ params }) => {
    const v = findVersion(String(params.vid));
    if (!v) return notFound();
    if (!v.redistributable) {
      return HttpResponse.json(errorBody("FORBIDDEN", "page images are not available for this document"), { status: 403 });
    }
    const out: PageImageResponse = {
      page: Number(params.n),
      page_image_url: `${MOCK_S3_BASE}/covlens/pages/${String(params.n)}.png`,
      expires_at: "2030-01-01T00:05:00Z",
      bboxes: [[0.1, 0.2, 0.6, 0.28]],
    };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/projects/:pid/rules`, ({ params, request }) => {
    const status = new URL(request.url).searchParams.get("status");
    const items: RuleVersionOut[] = RULES.filter((r) => r.project_id === params.pid)
      .filter((r) => status === null || status === "" || r.status === status)
      .map((r): RuleVersionOut => ({
        id: r.id,
        project_id: r.project_id,
        slot_key: r.slot_key,
        metric: r.metric,
        comparator: r.comparator,
        threshold: r.threshold,
        status: r.status,
        author: r.author,
        is_mock: r.is_mock,
        period: r.period,
        consequence: r.consequence,
        formula_id: r.formula_id,
        quote: r.quote,
        deductions: r.deductions,
        approvals: r.approvals,
      }));
    const out: ListResponse<RuleVersionOut> = { items, total: items.length };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/rule-versions/:rvid`, ({ params }) => {
    const r = RULES.find((x) => x.id === params.rvid);
    return r ? HttpResponse.json(r) : notFound();
  }),
  http.get(`${MOCK_API_BASE}/v1/projects/:pid/mappings`, ({ params }) => {
    const items: MappingOut[] = MAPPINGS.filter((m) => m.project_id === params.pid);
    const out: ListResponse<MappingOut> = { items, total: items.length };
    return HttpResponse.json(out);
  }),
  http.post(`${MOCK_API_BASE}/v1/runs\\:preview`, async ({ request }) => HttpResponse.json(previewFor((await request.json()) as RunRequest))),
  http.post(`${MOCK_API_BASE}/v1/runs`, async ({ request }) => {
    const out = createRun((await request.json()) as RunRequest);
    return HttpResponse.json(out, { status: out.existing ? 200 : 201 });
  }),
  http.get(`${MOCK_API_BASE}/v1/runs/:rid`, ({ params }) => {
    const run = readRun(String(params.rid));
    return run ? HttpResponse.json(run) : notFound();
  }),
  http.get(`${MOCK_API_BASE}/v1/runs/:rid/findings`, ({ params, request }) => {
    const rid = String(params.rid);
    if (!peekRun(rid)) return notFound();
    const q = new URL(request.url).searchParams;
    const items: FindingRow[] = listFindings(rid, { input_set_id: q.get("input_set_id"), type: q.get("type"), state: q.get("state") });
    const out: ListResponse<FindingRow> = { items, total: items.length };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/findings/:fid`, ({ params }) => {
    const f = findingDetail(String(params.fid));
    return f ? HttpResponse.json(f) : notFound();
  }),
];
