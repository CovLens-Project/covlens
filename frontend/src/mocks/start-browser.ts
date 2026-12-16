import { setMockApiBase } from "../lib/api";
import { MOCK_API_BASE } from "./handlers";
import { worker } from "./browser";
import { startInPageMocks } from "./in-page";

// The deployed page has no backend: unmatched requests (assets, HMR) must pass through untouched.
export async function startBrowserMocks(): Promise<void> {
  try {
    await worker.start({ onUnhandledRequest: "bypass", quiet: true });
  } catch (err) {
    // Without this, a refused worker registration leaves every API call unanswered and the
    // login screen only shows a generic error.
    console.warn("mock service worker unavailable, mocking in-page instead", err);
    worker.stop();
    startInPageMocks();
  }
  setMockApiBase(MOCK_API_BASE);
}
