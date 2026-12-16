import { BatchInterceptor } from "@mswjs/interceptors";
import { FetchInterceptor } from "@mswjs/interceptors/fetch";
import { XMLHttpRequestInterceptor } from "@mswjs/interceptors/XMLHttpRequest";
import { getResponse } from "msw";
import { handlers } from "./handlers";

// Same handlers as the service worker, answered inside the page by patching fetch and XHR.
// Used when the browser refuses the worker (embedded webviews, private windows, policies).
// Unlike the worker it cannot answer <img> loads, so mock page images stay blank there.
export function startInPageMocks(): () => void {
  const interceptor = new BatchInterceptor({
    name: "covlens-in-page-mocks",
    interceptors: [new FetchInterceptor(), new XMLHttpRequestInterceptor()],
  });
  interceptor.on("request", async ({ request, controller }) => {
    const response = await getResponse(handlers, request);
    if (response !== undefined) controller.respondWith(response);
  });
  interceptor.apply();
  return () => interceptor.dispose();
}
