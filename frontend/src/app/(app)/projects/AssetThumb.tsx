import type { components } from "@covlens/contracts";
import { Icon } from "../../../components/ui";
import styles from "./AssetThumb.module.css";

type AssetType = components["schemas"]["AssetType"];

// Wireframe v3 marks each asset with a glyph of its kind: waves for a subsea cable, a sun for solar.
const GLYPH: Record<AssetType, "approx" | "sun"> = { subsea_interconnector: "approx", solar: "sun" };

export function AssetThumb({ type, size = "xs" }: { type: AssetType | undefined; size?: "xs" | "sm" | "md" }) {
  const px = size === "xs" ? 15 : size === "sm" ? 20 : 22;
  return (
    <span className={`${styles.thumb} ${styles[size]}`} aria-hidden="true">
      <Icon name={type === undefined ? "layers" : GLYPH[type]} size={px} />
    </span>
  );
}
