import { afterEach, describe, expect, it } from "vitest";
import { HttpResponse, http } from "msw";
import { MOCK_API_BASE, MOCK_PASSWORD, MOCK_USERS, errorBody } from "../mocks/handlers";
import { server } from "../mocks/server";
import { ApiError, api } from "./api";
import { clearSession, getSession, getToken, resetAuthForTests, setSession } from "./auth";

afterEach(() => {
  clearSession();
  resetAuthForTests();
  window.sessionStorage.clear();
});

describe("api client", () => {
  it("parses the contract error format into ApiError", async () => {
    server.use(
      http.get(`${MOCK_API_BASE}/v1/me`, () =>
        HttpResponse.json({ error: { code: "forbidden", message: "no access", details: { need: "reviewer" } } }, { status: 403 }),
      ),
    );
    const err = await api.get("/v1/me").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 403, code: "forbidden", message: "이 작업을 할 권한이 없습니다.", serverMessage: "no access", details: { need: "reviewer" } });
  });

  it("shows the Korean line of the error code, not the server's English message", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/me`, () => HttpResponse.json({ error: { code: "PROJECT_NOT_FOUND", message: "project not found" } }, { status: 404 })));
    const err = (await api.get("/v1/me").catch((e: unknown) => e)) as ApiError;
    expect(err.message).toBe("사업을 찾을 수 없습니다.");
    expect(err.message).not.toMatch(/not found/);
  });

  it("keeps the status when the body is not the contract format", async () => {
    server.use(http.get(`${MOCK_API_BASE}/v1/me`, () => new HttpResponse("<html>bad gateway</html>", { status: 502 })));
    await expect(api.get("/v1/me")).rejects.toMatchObject({ status: 502, code: "unexpected_response" });
  });

  it("sends the bearer token when one is stored", async () => {
    setSession({ token: "mock-token-operator", user: MOCK_USERS.operator });
    await expect(api.get("/v1/me")).resolves.toMatchObject({ role: "operator" });
  });

  it("clears the session on a 401 from a protected endpoint", async () => {
    setSession({ token: "expired", user: MOCK_USERS.operator });
    await expect(api.get("/v1/me")).rejects.toMatchObject({ status: 401 });
    expect(getSession()).toBeNull();
    expect(window.sessionStorage.getItem("covlens.session")).toBeNull();
  });

  it("keeps the session when the login request itself gets 401", async () => {
    setSession({ token: "still-valid", user: MOCK_USERS.operator });
    server.use(http.post(`${MOCK_API_BASE}/v1/auth/login`, () => HttpResponse.json(errorBody("INVALID_CREDENTIALS", "x"), { status: 401 })));
    await expect(api.post("/v1/auth/login", { body: { email: "a", password: "b" } })).rejects.toBeInstanceOf(ApiError);
    expect(getToken()).toBe("still-valid");
  });

  it("returns the typed login response", async () => {
    const res = await api.post("/v1/auth/login", { body: { email: MOCK_USERS.reviewer.email, password: MOCK_PASSWORD } });
    expect(res.user.role).toBe("reviewer");
  });
});

describe("token storage", () => {
  it("uses sessionStorage and never localStorage", () => {
    setSession({ token: "t", user: MOCK_USERS.operator });
    expect(window.sessionStorage.getItem("covlens.session")).toContain('"token":"t"');
    expect(window.localStorage.length).toBe(0);
    resetAuthForTests();
    expect(getToken()).toBe("t");
  });
});
