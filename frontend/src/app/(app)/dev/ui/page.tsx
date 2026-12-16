import { notFound } from "next/navigation";
import { UiOverview } from "../../../../components/ui/UiOverview";

// Component overview for development only; not reachable in production builds.
export default function DevUiPage() {
  if (process.env.NODE_ENV === "production") notFound();
  return <UiOverview />;
}
