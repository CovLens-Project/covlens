import labels from "../labels.ko.json";

export type { components, paths } from "./schema";

export const LABELS_KO = labels;

export type Verdict = keyof typeof labels.verdict;
export type Flag = keyof typeof labels.flag;
export type RunStatus = keyof typeof labels.run_status;
