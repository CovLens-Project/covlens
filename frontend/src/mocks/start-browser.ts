import { setMockApiBase } from "../lib/api";
import { MOCK_API_BASE } from "./handlers";
import { worker } from "./browser";

// The deployed page has no backend: unmatched requests (assets, HMR) must pass through untouched.
export async function startBrowserMocks(): Promise<void> {
  await worker.start({ onUnhandledRequest: "bypass", quiet: true });
  setMockApiBase(MOCK_API_BASE);
}
