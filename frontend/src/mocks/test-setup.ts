import { afterAll, afterEach, beforeAll } from "vitest";
import { MOCK_API_BASE, resetMockState } from "./handlers";
import { server } from "./server";

process.env.NEXT_PUBLIC_API_BASE_URL = MOCK_API_BASE;

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  server.resetHandlers();
  resetMockState();
});
afterAll(() => server.close());
