import { labelFor } from "../../components/ui/labels";

// Placeholder dashboard; real screens arrive with G-03..G-09 (docs/design/07_WORK_BREAKDOWN.md).
export default function Home() {
  return (
    <>
      <h1>{labelFor("shell", "brand")}</h1>
      <p>{labelFor("shell", "tagline")}</p>
    </>
  );
}
