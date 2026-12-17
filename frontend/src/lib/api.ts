import { LABELS_KO, type components, type paths } from "@covlens/contracts";
import { clearSession, getToken, setLogoutReason } from "./auth";

type ErrorBody = components["schemas"]["ErrorBody"];
type Method = "get" | "post" | "put" | "patch" | "delete";

type JsonOf<T> = T extends { content: { "application/json": infer B } } ? B : never;
type Op<P extends keyof paths, M extends Method> = paths[P] extends Record<M, infer O> ? O : never;
type Defined<T> = Exclude<T, undefined | never>;
type RequestBodyOf<O> = O extends { requestBody: infer R } ? JsonOf<Defined<R>> : never;
type OkResponseOf<O> = O extends { responses: infer R }
  ? R extends { 200: infer S }
    ? JsonOf<S>
    : R extends { 201: infer S }
      ? JsonOf<S>
      : R extends { 202: infer S }
        ? JsonOf<S>
        : void
  : never;
type PathParamsOf<O> = O extends { parameters: { path?: infer P } }
  ? P extends Record<string, string | number>
    ? P
    : never
  : never;
type QueryOf<O> = O extends { parameters: { query?: infer Q } } ? Exclude<Q, undefined> : never;

type Options<O> = ([RequestBodyOf<O>] extends [never] ? { body?: undefined } : { body: RequestBodyOf<O> }) &
  ([PathParamsOf<O>] extends [never] ? { params?: undefined } : { params: PathParamsOf<O> }) &
  ([QueryOf<O>] extends [never] ? { query?: undefined } : { query?: QueryOf<O> });

const CODE_TEXT = LABELS_KO.api_error as Record<string, string>;
const STATUS_TEXT = LABELS_KO.api_status as Record<string, string>;

// The screen shows Korean only: the code's line when the dictionary has one, else one line per status class.
// A server message that is already Korean (some endpoints send one, e.g. a duplicate code) is kept.
const HANGUL = /[\uAC00-\uD7A3]/;

function koreanMessage(status: number, code: string, message: string): string {
  if (HANGUL.test(message)) return message;
  return CODE_TEXT[code] ?? STATUS_TEXT[String(status)] ?? (status >= 500 ? STATUS_TEXT["5xx"] : STATUS_TEXT.other) ?? "";
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown> | undefined;
  // The server's own (English) message; never shown, kept for diagnosis.
  readonly serverMessage: string;

  constructor(status: number, code: string, message: string, details?: Record<string, unknown>) {
    super(koreanMessage(status, code, message));
    this.serverMessage = message;
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

const LOGIN_PATH = "/v1/auth/login";

// Set by the browser mock server (mocks/start-browser.ts) so api.ts never imports mock code.
let mockApiBase = "";
export function setMockApiBase(base: string): void {
  mockApiBase = base;
}

function baseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
  return (configured === "" ? mockApiBase : configured).replace(/\/$/, "");
}

function isErrorBody(value: unknown): value is ErrorBody {
  if (typeof value !== "object" || value === null) return false;
  const v = value as { code?: unknown; message?: unknown };
  return typeof v.code === "string" && typeof v.message === "string";
}

async function toApiError(res: Response): Promise<ApiError> {
  let payload: unknown;
  try {
    payload = await res.json();
  } catch {
    payload = undefined;
  }
  const inner = typeof payload === "object" && payload !== null ? (payload as { error?: unknown }).error : undefined;
  if (isErrorBody(inner)) return new ApiError(res.status, inner.code, inner.message, inner.details);
  // Not the contract's error shape (proxy page, framework 422): keep the status, do not invent a code.
  return new ApiError(res.status, "unexpected_response", res.statusText || `HTTP ${res.status}`);
}

function fillPath(path: string, params: Record<string, string | number> | undefined): string {
  return path.replace(/\{(\w+)\}/g, (_, name: string) => {
    const value = params?.[name];
    if (value === undefined) throw new Error(`Missing path parameter: ${name}`);
    return encodeURIComponent(String(value));
  });
}

async function request<P extends keyof paths, M extends Method>(
  method: M,
  path: P,
  options: Options<Op<P, M>> | undefined,
): Promise<OkResponseOf<Op<P, M>>> {
  const opts = (options ?? {}) as {
    body?: unknown;
    params?: Record<string, string | number>;
    query?: Record<string, unknown>;
  };
  const url = new URL(`${baseUrl()}${fillPath(path as string, opts.params)}`, "http://placeholder.invalid");
  const target = baseUrl() === "" ? `${url.pathname}${url.search}` : url.toString();
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null) search.set(k, String(v));
  }
  const qs = search.toString();
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = getToken();
  if (token !== null) headers.Authorization = `Bearer ${token}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";

  const res = await fetch(qs === "" ? target : `${target}${target.includes("?") ? "&" : "?"}${qs}`, {
    method: method.toUpperCase(),
    headers,
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
  });

  if (!res.ok) {
    // The login request's own 401 is a form error, not an expired session.
    const err = await toApiError(res);
    if (res.status === 401 && path !== LOGIN_PATH) {
      setLogoutReason(err.code);
      clearSession();
    }
    throw err;
  }
  if (res.status === 204) return undefined as OkResponseOf<Op<P, M>>;
  return (await res.json()) as OkResponseOf<Op<P, M>>;
}

export const api = {
  get: <P extends keyof paths>(path: P, options?: Options<Op<P, "get">>) => request("get", path, options),
  post: <P extends keyof paths>(path: P, options?: Options<Op<P, "post">>) => request("post", path, options),
  put: <P extends keyof paths>(path: P, options?: Options<Op<P, "put">>) => request("put", path, options),
  patch: <P extends keyof paths>(path: P, options?: Options<Op<P, "patch">>) => request("patch", path, options),
  delete: <P extends keyof paths>(path: P, options?: Options<Op<P, "delete">>) => request("delete", path, options),
};
