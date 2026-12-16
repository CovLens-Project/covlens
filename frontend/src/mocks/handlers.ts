import type { components } from "@covlens/contracts";
import { http, HttpResponse } from "msw";

type UserOut = components["schemas"]["UserOut"];
type LoginRequest = components["schemas"]["LoginRequest"];
type LoginResponse = components["schemas"]["LoginResponse"];
type ErrorResponse = components["schemas"]["ErrorResponse"];

export const MOCK_API_BASE = "http://api.test";

export const MOCK_PASSWORD = "mock-pass";

export const MOCK_USERS = {
  operator: { id: "00000000-0000-4000-8000-000000000001", email: "operator@mock.test", display_name: "모의 운용역", role: "operator" },
  reviewer: { id: "00000000-0000-4000-8000-000000000002", email: "reviewer@mock.test", display_name: "모의 검토자", role: "reviewer" },
} as const satisfies Record<string, UserOut>;

const tokenFor = (user: UserOut) => `mock-token-${user.role}`;

export function errorBody(code: string, message: string): ErrorResponse {
  return { error: { code, message } };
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
];
