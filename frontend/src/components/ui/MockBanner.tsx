import { isMockMode } from "../../lib/mock-mode";
import styles from "./MockBanner.module.css";
import { labelFor } from "./labels";

// No off switch by design: the mock marking must not be removable from a mock-mode screen.
export function MockBanner() {
  if (!isMockMode()) return null;
  return (
    <div role="status" className={styles.banner}>
      {labelFor("mock_mode", "banner")}
    </div>
  );
}
