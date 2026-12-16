import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { MOCK_API_BASE, MOCK_PASSWORD, MOCK_S3_BASE, MOCK_USERS } from "./handlers";
import { startInPageMocks } from "./in-page";
import { server } from "./server";

// The shared node server would answer first and hide whether the in-page mocks work.
let stop: () => void = () => {};
beforeAll(() => {
  server.close();
  stop = startInPageMocks();
});
afterAll(() => stop());

describe("in-page mocks", () => {
  it("answers the login call through fetch", async () => {
    const res = await fetch(`${MOCK_API_BASE}/v1/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: MOCK_USERS.operator.email, password: MOCK_PASSWORD }),
    });
    expect(res.status).toBe(200);
    expect(((await res.json()) as { user: { email: string } }).user.email).toBe(MOCK_USERS.operator.email);
  });

  it("answers the mock upload through XMLHttpRequest", async () => {
    const status = await new Promise<number>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", `${MOCK_S3_BASE}/covlens/uploads/a.pdf`);
      xhr.onload = () => resolve(xhr.status);
      xhr.onerror = () => reject(new Error("xhr failed"));
      xhr.send("x");
    });
    expect(status).toBe(200);
  });
});
