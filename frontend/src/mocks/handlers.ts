import type { components } from "@covlens/contracts";
import { http, HttpResponse } from "msw";
import { dashboard } from "./dashboard";
import { historyFor } from "./history";
import { addPublishedFollowUps, followUpOf, listFollowUps, patchFollowUp, resetFollowUps } from "./follow-ups";
import { actualsFor, dueChecksFor, runsFor } from "./assets";
import { addPublication, publicationOf, reportsFor, resetReports } from "./reports";
import { allProjects, createProject, findProject, resetProjects, updateProject } from "./projects";
import { findingDetail, listFindings } from "./findings";
import { auditOf } from "./audit";
import { allChecked, checklistOf, putChecklist, putDraft, recordClose, recordDecisions, recordPublish, reportDraftOf, requestsOf, resetReview } from "./review";
import { createRun, isWaitingReview, peekRun, previewFor, readRun, resetRuns, setRunStatus } from "./runs";
import { alertPolicyFor, actualsBucketsFor, actualsSeriesFor, coverageFor, marketFor } from "./asset-extras";
import { CLAUSES, DOCUMENTS, MAPPING_DETAILS, MAPPINGS_ALL, RULES, VID_CONTRACT, VID_MODEL, clausesOf, latestMappings, latestRules, mappingUsedBy } from "./data";

type UserOut = components["schemas"]["UserOut"];
type FollowUpPatch = components["schemas"]["FollowUpPatch"];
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
type ProjectCreate = components["schemas"]["ProjectCreate"];
type ProjectUpdate = components["schemas"]["ProjectUpdate"];
type ClauseOut = components["schemas"]["ClauseOut"];
type DocumentUpdate = components["schemas"]["DocumentUpdate"];
type DocumentVersionUpdate = components["schemas"]["DocumentVersionUpdate"];
type ClauseDiffItem = components["schemas"]["ClauseDiffItem"];
type VersionCompareResponse = components["schemas"]["VersionCompareResponse"];
type TranslationRequestOut = components["schemas"]["TranslationRequestOut"];
type RuleVersionOut = components["schemas"]["RuleVersionOut"];
type MappingOut = components["schemas"]["MappingOut"];
type MappingDetail = components["schemas"]["MappingDetail"];
type PageImageResponse = components["schemas"]["PageImageResponse"];
type RunRequest = components["schemas"]["RunRequest"];
type FindingRow = components["schemas"]["FindingRow"];
type ChecklistItem = components["schemas"]["ChecklistItem"];
type ChecklistResponse = components["schemas"]["ChecklistResponse"];
type ChecklistPutRequest = components["schemas"]["ChecklistPutRequest"];
type ReviewResponse = components["schemas"]["ReviewResponse"];
type PublishRequest = components["schemas"]["PublishRequest"];
type DecisionIn = components["schemas"]["DecisionIn"];
type ReportDraftPutRequest = components["schemas"]["ReportDraftPutRequest"];
type DecisionsRequest = components["schemas"]["DecisionsRequest"];
type DecisionsResponse = components["schemas"]["DecisionsResponse"];
type ListResponse<T> = { items: T[]; total: number };

// https: Chrome blocks http requests from the https Vercel page as mixed content before the
// service worker can answer them.
export const MOCK_API_BASE = "https://api.test";

export const MOCK_S3_BASE = "https://mock-s3.local";

export const MOCK_PASSWORD = "mock-pass";

export const MOCK_USERS = {
  operator: { id: "00000000-0000-4000-8000-000000000001", email: "operator@mock.test", display_name: "김운용", role: "operator" },
  reviewer: { id: "00000000-0000-4000-8000-000000000002", email: "reviewer@mock.test", display_name: "박검토", role: "reviewer" },
} as const satisfies Record<string, UserOut>;

const tokenFor = (user: UserOut) => `mock-token-${user.role}`;

export function errorBody(code: string, message: string): ErrorResponse {
  return { error: { code, message } };
}

// Documents registered through the mock upload flow; each reports "running" once, then "done".
const registered = new Map<string, { doc: DocumentDetail; reads: number }>();

// Edits, deletions and retries change a private copy so the exported fixtures stay as written.
let docs: DocumentDetail[] = structuredClone(DOCUMENTS);
// Versions asked to be processed again: the first reads say queued, then running, then done.
const reprocessing = new Map<string, number>();
// Clauses whose translation was requested again; a second request is refused like the queue would.
const translationQueued = new Set<string>();
// Versions a run or a cell mapping points to (409 on delete); the mock has no runs to look them up in.
const PINNED_VERSIONS = new Set<string>([VID_CONTRACT]);
const MAPPED_VERSIONS = new Set<string>([VID_MODEL]);

export function resetMockState(): void {
  docs = structuredClone(DOCUMENTS);
  reprocessing.clear();
  translationQueued.clear();
  registered.clear();
  resetRuns();
  resetProjects();
  resetReview();
  resetFollowUps();
  resetReports();
}

const apiError = (status: number, code: string) => HttpResponse.json(errorBody(code, code), { status });

function latestOf(doc: DocumentDetail): DocumentVersionOut | undefined {
  return doc.versions[0];
}

function toDocumentOut(d: DocumentDetail): DocumentOut {
  return { id: d.id, project_id: d.project_id, role: d.role, folder: d.folder, title: d.title, is_mock: d.is_mock, source_url: d.source_url, latest_version: d.latest_version };
}

const notFound = () => HttpResponse.json(errorBody("NOT_FOUND", "not found"), { status: 404 });

function allDocuments(): DocumentDetail[] {
  return [...docs, ...Array.from(registered.values(), (r) => r.doc)];
}

function findVersion(vid: string): DocumentVersionOut | undefined {
  return allDocuments()
    .flatMap((d) => d.versions)
    .find((v) => v.id === vid);
}

// The mock tokens carry the role, so the handlers can enforce 05 §1 (reviewer includes operator).
function reviewerOf(request: Request): UserOut | undefined {
  return Object.values(MOCK_USERS).find((u) => request.headers.get("Authorization") === `Bearer ${tokenFor(u)}` && u.role === "reviewer");
}

const forbidden = () => HttpResponse.json(errorBody("FORBIDDEN", "reviewer role required"), { status: 403 });
const invalid = (message: string) => HttpResponse.json(errorBody("VALIDATION_ERROR", message), { status: 422 });
// D-41: the first decision the graph's allowed table would refuse, as the 422 details; undefined when all pass.
const ALLOWED: Record<string, readonly string[]> = { approve: ["rule", "mapping", "interpretation", "version_conflict", "missing_type"], revise: ["rule", "interpretation"], reject: ["rule", "mapping", "interpretation"] };
function checkDecisions(decisions: readonly DecisionIn[], requests: readonly components["schemas"]["ReviewRequestOut"][]): { index: number; reason: string } | undefined {
  const seen = new Set<string>();
  // F-04: a request-less approve confirms the run; it goes alone and only when nothing is pending.
  if (decisions.some((d) => d.action === "approve" && !d.request_id)) {
    if (decisions.some((d) => d.reason.trim() === "")) return { index: 0, reason: "reason_blank" };
    if (decisions.length > 1) return { index: decisions.findIndex((d) => d.action === "approve" && !d.request_id), reason: "run_confirmation_not_alone" };
    return requests.some((r) => r.status === "pending") ? { index: 0, reason: "pending_requests_remain" } : undefined;
  }
  for (const [index, d] of decisions.entries()) {
    const bad = (reason: string) => ({ index, reason });
    if (d.reason.trim() === "") return bad("reason_blank");
    const req = requests.find((r) => r.id === d.request_id);
    if (d.request_id && !req) return bad("request_not_in_run");
    if (d.action in ALLOWED) {
      if (!req) return bad("request_required");
      if (!ALLOWED[d.action]!.includes(req.kind)) return bad("action_not_allowed_for_kind");
    }
    if (req) {
      if (seen.has(req.id)) return bad("request_decided_twice");
      seen.add(req.id);
    }
    const payload = d.payload ?? {};
    if (d.action === "revise" && Object.keys(payload).length === 0) return bad("revise_payload_empty");
    if (d.action === "approve" && req?.kind === "interpretation") {
      if (payload.interpretation === undefined) return bad("interpretation_missing");
      if (!req.options.some((o) => o.value === payload.interpretation)) return bad("interpretation_out_of_range");
    }
    if (d.action === "approve" && req?.kind === "version_conflict" && !req.options.some((o) => o.value === payload.document_version_id)) return bad("document_version_not_offered");
    if (d.action === "supplement" && payload.requested_items !== undefined && !Array.isArray(payload.requested_items)) return bad("requested_items_invalid");
  }
  return undefined;
}

const notWaiting = () => HttpResponse.json(errorBody("RUN_NOT_WAITING_REVIEW", "run is not waiting for review"), { status: 409 });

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
  http.get(`${MOCK_API_BASE}/v1/follow-ups`, ({ request }) => {
    const q = new URL(request.url).searchParams;
    const rows = listFollowUps({ status: q.get("status"), overdue: q.get("overdue"), project_id: q.get("project_id") });
    return HttpResponse.json({ items: rows, total: rows.length });
  }),
  http.get(`${MOCK_API_BASE}/v1/follow-ups/:fuid`, ({ params }) => {
    const f = followUpOf(String(params.fuid));
    return f ? HttpResponse.json(f) : notFound();
  }),
  http.patch(`${MOCK_API_BASE}/v1/follow-ups/:fuid`, async ({ params, request }) => {
    const reviewer = reviewerOf(request);
    if (!reviewer) return forbidden();
    const body = (await request.json()) as FollowUpPatch;
    if (body.status === "done" && !body.note?.trim()) return invalid("closing a follow-up needs a note");
    const f = patchFollowUp(String(params.fuid), body, reviewer.display_name);
    return f ? HttpResponse.json(f) : notFound();
  }),
  http.get(`${MOCK_API_BASE}/v1/history`, ({ request }) => {
    const items = historyFor(new URL(request.url).searchParams.get("project_id"));
    return HttpResponse.json({ items, total: items.length });
  }),
  http.get(`${MOCK_API_BASE}/v1/dashboard`, ({ request }) => HttpResponse.json(dashboard(new URL(request.url).searchParams.get("period")))),
  http.get(`${MOCK_API_BASE}/v1/projects`, () => {
    const items: ProjectSummary[] = allProjects();
    const out: ListResponse<ProjectSummary> = { items, total: items.length };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/projects/:pid`, ({ params }) => {
    const p = findProject(String(params.pid));
    return p ? HttpResponse.json(p) : notFound();
  }),
  http.post(`${MOCK_API_BASE}/v1/projects`, async ({ request }) => {
    const p = createProject((await request.json()) as ProjectCreate);
    return p === "conflict" ? HttpResponse.json(errorBody("PROJECT_CODE_TAKEN", "이미 쓰는 자산코드입니다."), { status: 409 }) : HttpResponse.json(p, { status: 201 });
  }),
  http.patch(`${MOCK_API_BASE}/v1/projects/:pid`, async ({ params, request }) => {
    const p = updateProject(String(params.pid), (await request.json()) as ProjectUpdate);
    return p ? HttpResponse.json(p) : notFound();
  }),
  http.get(`${MOCK_API_BASE}/v1/projects/:pid/actuals`, ({ params, request }) => {
    const items = actualsFor(String(params.pid));
    const q = new URL(request.url).searchParams;
    const window = { metric: q.get("metric"), from: q.get("from"), to: q.get("to") };
    if (q.get("bucket") === "month") {
      const { outages } = actualsSeriesFor(String(params.pid), window);
      return HttpResponse.json({ items, total: items.length, series: [], buckets: actualsBucketsFor(String(params.pid), window), outages });
    }
    const extra = actualsSeriesFor(String(params.pid), window);
    return HttpResponse.json({ items, total: items.length, ...extra });
  }),
  http.get(`${MOCK_API_BASE}/v1/checks/due`, ({ request }) => {
    const items = dueChecksFor(new URL(request.url).searchParams.get("project_id"));
    return HttpResponse.json({ items, total: items.length });
  }),
  http.get(`${MOCK_API_BASE}/v1/runs`, ({ request }) => {
    const items = runsFor(new URL(request.url).searchParams.get("project_id"));
    return HttpResponse.json({ items, total: items.length });
  }),
  http.get(`${MOCK_API_BASE}/v1/reports`, ({ request }) => {
    const q = new URL(request.url).searchParams;
    const pub = q.get("published");
    const items = reportsFor(q.get("project_id"), pub === null ? null : pub === "true");
    return HttpResponse.json({ items, total: items.length });
  }),
  http.get(`${MOCK_API_BASE}/v1/publications/:pubid`, ({ params }) => {
    const p = publicationOf(String(params.pubid));
    return p ? HttpResponse.json(p) : notFound();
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
    const d = docs.find((x) => x.id === params.did);
    if (!d) return notFound();
    for (const v of d.versions) {
      const reads = reprocessing.get(v.id);
      if (reads === undefined) continue;
      reprocessing.set(v.id, reads + 1);
      v.ingest_status = reads < 1 ? "queued" : reads < 2 ? "running" : "done";
      if (v.ingest_status === "done") reprocessing.delete(v.id);
    }
    d.latest_version = latestOf(d) ?? null;
    return HttpResponse.json(d);
  }),
  http.patch(`${MOCK_API_BASE}/v1/documents/:did`, async ({ params, request }) => {
    const d = allDocuments().find((x) => x.id === params.did);
    if (!d) return apiError(404, "DOCUMENT_NOT_FOUND");
    const body = (await request.json()) as DocumentUpdate;
    if (body.title === null) return apiError(422, "FIELD_NOT_NULLABLE");
    if (body.title !== undefined) d.title = body.title;
    if (body.folder !== undefined) d.folder = body.folder ?? "";
    return HttpResponse.json(toDocumentOut(d));
  }),
  http.patch(`${MOCK_API_BASE}/v1/document-versions/:vid`, async ({ params, request }) => {
    const v = findVersion(String(params.vid));
    if (!v) return apiError(404, "VERSION_NOT_FOUND");
    const body = (await request.json()) as DocumentVersionUpdate;
    const from = body.valid_from === undefined ? v.valid_from : body.valid_from;
    const to = body.valid_to === undefined ? v.valid_to : body.valid_to;
    if (from && to && from > to) return apiError(422, "INVALID_VALIDITY_PERIOD");
    if (body.valid_from !== undefined) v.valid_from = body.valid_from;
    if (body.valid_to !== undefined) v.valid_to = body.valid_to;
    if (body.note !== undefined) v.note = body.note;
    return HttpResponse.json(v);
  }),
  http.get(`${MOCK_API_BASE}/v1/documents/:did/compare`, ({ params, request }) => {
    const d = allDocuments().find((x) => x.id === params.did);
    if (!d) return apiError(404, "DOCUMENT_NOT_FOUND");
    const q = new URL(request.url).searchParams;
    const from = q.get("from") ?? "";
    const to = q.get("to") ?? "";
    if (![from, to].every((id) => d.versions.some((v) => v.id === id))) return apiError(422, "VERSION_NOT_IN_DOCUMENT");
    const old = new Map(clausesOf(from).map((c) => [c.clause_no, c]));
    const now = new Map(clausesOf(to).map((c) => [c.clause_no, c]));
    const item = (c: ClauseOut, extra: Partial<ClauseDiffItem> = {}): ClauseDiffItem => ({ clause_no: c.clause_no, heading: c.heading, excerpt: c.excerpt, ...extra });
    const added = [...now.values()].filter((c) => !old.has(c.clause_no)).map((c) => item(c));
    const removed = [...old.values()].filter((c) => !now.has(c.clause_no)).map((c) => item(c));
    const changed = [...now.values()].filter((c) => old.has(c.clause_no) && old.get(c.clause_no)!.excerpt !== c.excerpt).map((c) => item(c, { from_excerpt: old.get(c.clause_no)!.excerpt }));
    const same = [...now.values()].filter((c) => old.has(c.clause_no) && old.get(c.clause_no)!.excerpt === c.excerpt).map((c) => item(c));
    const out: VersionCompareResponse = {
      document_id: d.id,
      from_version_id: from,
      to_version_id: to,
      counts: { added: added.length, removed: removed.length, changed: changed.length, same: same.length },
      added,
      removed,
      changed,
      same,
    };
    return HttpResponse.json(out);
  }),
  http.delete(`${MOCK_API_BASE}/v1/document-versions/:vid`, ({ params }) => {
    const vid = String(params.vid);
    const d = allDocuments().find((x) => x.versions.some((v) => v.id === vid));
    const v = d?.versions.find((x) => x.id === vid);
    if (!d || !v) return apiError(404, "VERSION_NOT_FOUND");
    if (PINNED_VERSIONS.has(vid)) return apiError(409, "VERSION_PINNED");
    if (MAPPED_VERSIONS.has(vid)) return apiError(409, "VERSION_IN_USE");
    if (v.ingest_status === "running") return apiError(409, "VERSION_INGESTING");
    d.versions = d.versions.filter((x) => x.id !== vid);
    d.latest_version = latestOf(d) ?? null;
    d.ingest_failures = (d.ingest_failures ?? []).filter((f) => f.version_id !== vid);
    if (d.versions.length === 0) {
      docs = docs.filter((x) => x.id !== d.id);
      registered.delete(d.id);
    }
    return new HttpResponse(null, { status: 204 });
  }),
  http.post(`${MOCK_API_BASE}/v1/document-versions/:vid/ingest\\:retry`, ({ params }) => {
    const vid = String(params.vid);
    const v = findVersion(vid);
    if (!v) return apiError(404, "VERSION_NOT_FOUND");
    if (v.ingest_status !== "failed") return apiError(409, "INGEST_NOT_FAILED");
    v.ingest_status = "queued";
    reprocessing.set(vid, 0);
    const d = allDocuments().find((x) => x.versions.some((y) => y.id === vid));
    if (d) d.ingest_failures = (d.ingest_failures ?? []).filter((f) => f.version_id !== vid);
    return HttpResponse.json(v, { status: 202 });
  }),
  http.post(`${MOCK_API_BASE}/v1/clauses/:cid/translation`, ({ params }) => {
    const cid = String(params.cid);
    const clause = CLAUSES.find((c) => c.id === cid);
    if (!clause) return apiError(404, "CLAUSE_NOT_FOUND");
    if (clause.translation.status !== "failed" && clause.translation.status !== "check_failed") return apiError(409, "TRANSLATION_NOT_RETRYABLE");
    if (translationQueued.has(cid)) return apiError(409, "TRANSLATION_ALREADY_QUEUED");
    translationQueued.add(cid);
    const out: TranslationRequestOut = { clause_id: cid, job_id: "90000000-0000-4000-8000-000000000001" };
    return HttpResponse.json(out, { status: 202 });
  }),
  http.get(`${MOCK_API_BASE}/v1/document-versions/:vid/clauses`, ({ params, request }) => {
    if (!findVersion(String(params.vid))) return notFound();
    const q = new URL(request.url).searchParams.get("q")?.toLowerCase();
    const items: ClauseOut[] = clausesOf(String(params.vid))
      .filter((c) => q === undefined || q === "" || `${c.clause_no} ${c.heading ?? ""} ${c.excerpt}`.toLowerCase().includes(q));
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
    // Newest version per slot only, the status filter on that newest version (D-46).
    const items: RuleVersionOut[] = latestRules(String(params.pid))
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
    const items: MappingOut[] = latestMappings(String(params.pid));
    const out: ListResponse<MappingOut> = { items, total: items.length };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/mappings/:mid`, ({ params }) => {
    const m = MAPPINGS_ALL.find((x) => x.id === params.mid);
    const extra = MAPPING_DETAILS[String(params.mid)];
    if (!m) return HttpResponse.json(errorBody("MAPPING_NOT_FOUND", "Mapping not found"), { status: 404 });
    const out: MappingDetail = { ...m, row_label: null, value: null, unit: null, formula: null, formula_refs: [], approvals: [], document_version_id: "40000000-0000-4000-8000-000000000002", ...extra, used_by: mappingUsedBy(m) };
    return HttpResponse.json(out);
  }),
  http.get(`${MOCK_API_BASE}/v1/projects/:pid/alert-policy`, ({ params }) => {
    const out = alertPolicyFor(String(params.pid));
    return out ? HttpResponse.json(out) : notFound();
  }),
  http.get(`${MOCK_API_BASE}/v1/runs/:rid/coverage`, ({ params }) => {
    const out = coverageFor(String(params.rid));
    return out ? HttpResponse.json(out) : HttpResponse.json(errorBody("COVERAGE_NOT_FOUND", "Coverage report not found"), { status: 404 });
  }),
  http.get(`${MOCK_API_BASE}/v1/runs/:rid/market-snapshots`, ({ params }) => {
    const items = marketFor(String(params.rid));
    return HttpResponse.json({ items, total: items.length });
  }),
  http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:retry`, ({ params }) => {
    const rid = String(params.rid);
    const run = peekRun(rid);
    if (!run) return notFound();
    if (run.status !== "failed") return HttpResponse.json({ error: { code: "RUN_NOT_FAILED", message: "Run has not failed", details: { status: run.status } } }, { status: 409 });
    // No graph to continue: the retried run lands at the review stop, like the other mock transitions.
    setRunStatus(rid, "waiting_review");
    return HttpResponse.json({ status: "queued" }, { status: 200 });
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
  http.get(`${MOCK_API_BASE}/v1/runs/:rid/checklist`, ({ params }) => {
    const rid = String(params.rid);
    if (!peekRun(rid)) return notFound();
    const items = checklistOf(rid);
    const out: ChecklistResponse = { items, total: items.length, all_checked: allChecked(rid) };
    return HttpResponse.json(out);
  }),
  http.put(`${MOCK_API_BASE}/v1/runs/:rid/checklist/:fid`, async ({ params, request }) => {
    const rid = String(params.rid);
    if (!peekRun(rid)) return notFound();
    const reviewer = reviewerOf(request);
    if (!reviewer) return forbidden();
    const body = (await request.json()) as ChecklistPutRequest;
    if (body.note.trim() === "") return HttpResponse.json(errorBody("INVALID_NOTE", "A note is required"), { status: 422 });
    if (!isWaitingReview(rid)) return notWaiting();
    const item: ChecklistItem | undefined = putChecklist(rid, String(params.fid), body.status, body.note, reviewer.id);
    return item ? HttpResponse.json(item) : HttpResponse.json(errorBody("CHECKLIST_ITEM_NOT_FOUND", "Checklist item not found"), { status: 404 });
  }),
  http.get(`${MOCK_API_BASE}/v1/runs/:rid/review`, ({ params }) => {
    const rid = String(params.rid);
    if (!peekRun(rid)) return notFound();
    const out: ReviewResponse = { locked: !allChecked(rid), requests: requestsOf(rid) };
    return HttpResponse.json(out);
  }),
  http.post(`${MOCK_API_BASE}/v1/runs/:rid/decisions`, async ({ params, request }) => {
    const rid = String(params.rid);
    if (!peekRun(rid)) return notFound();
    if (!reviewerOf(request)) return forbidden();
    const body = (await request.json()) as DecisionsRequest;
    if (body.decisions.length === 0 || body.decisions.some((d) => d.reason === "")) return invalid("reason must not be empty");
    if (!isWaitingReview(rid)) return notWaiting();
    if (!allChecked(rid)) return HttpResponse.json(errorBody("CHECKLIST_LOCKED", "checklist is not complete"), { status: 409 });
    const bad = checkDecisions(body.decisions, requestsOf(rid));
    if (bad) return HttpResponse.json({ error: { code: "INVALID_DECISION", message: "A decision cannot be applied", details: bad } }, { status: 422 });
    recordDecisions(rid, body.decisions);
    // 03 §2.3: a general supplement stops without resuming, reject_run ends the run, the rest resume.
    let out: DecisionsResponse;
    if (body.decisions.some((d) => d.action === "supplement")) out = { route: "supplement", status: "waiting_supplement" };
    else if (body.decisions.some((d) => d.action === "reject_run")) out = { route: "reject_run", status: "rejected" };
    else if (body.decisions.some((d) => d.action === "revise")) out = { route: "revise_rules", status: "running" };
    else out = { route: "approve", status: "running" };
    // The mock has no graph to resume, so an approval lands straight at the publish gate with its draft.
    setRunStatus(rid, out.status === "running" && out.route === "approve" ? "waiting_publish" : out.status);
    return HttpResponse.json(out, { status: 202 });
  }),
  http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:resume-after-supplement`, ({ params }) => {
    const rid = String(params.rid);
    const run = peekRun(rid);
    if (!run) return notFound();
    if (run.status !== "waiting_supplement") return HttpResponse.json(errorBody("RUN_NOT_WAITING_SUPPLEMENT", "run is not waiting for a supplement"), { status: 409 });
    // No graph to resume: the run goes back to the review stop.
    setRunStatus(rid, "waiting_review");
    return HttpResponse.json({ status: "queued" });
  }),
  http.put(`${MOCK_API_BASE}/v1/runs/:rid/report-draft`, async ({ params, request }) => {
    const run = peekRun(String(params.rid));
    if (!run) return notFound();
    const reviewer = reviewerOf(request);
    if (!reviewer) return forbidden();
    if (run.status !== "waiting_publish") return HttpResponse.json(errorBody("RUN_NOT_WAITING_PUBLISH", "run is not waiting to publish"), { status: 409 });
    return HttpResponse.json(putDraft(run, (await request.json()) as ReportDraftPutRequest, reviewer.id));
  }),
  http.get(`${MOCK_API_BASE}/v1/runs/:rid/audit`, ({ params }) => {
    const out = auditOf(String(params.rid));
    return out ? HttpResponse.json(out) : notFound();
  }),
  http.get(`${MOCK_API_BASE}/v1/runs/:rid/report-draft`, ({ params }) => {
    const run = peekRun(String(params.rid));
    if (!run) return notFound();
    if (run.status !== "waiting_publish" && run.status !== "published") return HttpResponse.json(errorBody("REPORT_DRAFT_NOT_FOUND", "Report draft not found"), { status: 404 });
    return HttpResponse.json(reportDraftOf(run));
  }),
  http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:reject`, async ({ params, request }) => {
    const rid = String(params.rid);
    const run = peekRun(rid);
    if (!run) return notFound();
    if (!reviewerOf(request)) return forbidden();
    const body = (await request.json()) as { reason?: string };
    if ((body.reason ?? "").trim() === "") return HttpResponse.json(errorBody("REASON_REQUIRED", "reason must not be empty"), { status: 422 });
    if (run.status !== "waiting_publish" && run.status !== "waiting_supplement") return HttpResponse.json(errorBody("RUN_NOT_CLOSABLE", "run cannot be closed in this state"), { status: 409 });
    recordClose(rid, body.reason ?? "");
    setRunStatus(rid, "rejected");
    return HttpResponse.json({ status: "rejected" });
  }),
  http.post(`${MOCK_API_BASE}/v1/runs/:rid\\:publish`, async ({ params, request }) => {
    const rid = String(params.rid);
    const run = peekRun(rid);
    if (!run) return notFound();
    const reviewer = reviewerOf(request);
    if (!reviewer) return forbidden();
    if (run.status !== "waiting_publish") return HttpResponse.json(errorBody("RUN_NOT_WAITING_PUBLISH", "run is not waiting to publish"), { status: 409 });
    const issues = reportDraftOf(run).validation.issues ?? [];
    if (issues.length > 0) return HttpResponse.json({ error: { code: "DRAFT_HAS_ISSUES", message: "The draft has problems", details: { issues } } }, { status: 409 });
    const body = (await request.json()) as PublishRequest;
    recordPublish(rid, body);
    addPublishedFollowUps(run, body);
    addPublication(rid, reportDraftOf(run).sections, reviewer.display_name);
    setRunStatus(rid, "published");
    // The real API answers 202 `queued` and the worker publishes; the mock lands on the end state at once.
    return HttpResponse.json({ status: "queued" }, { status: 202 });
  }),
];
