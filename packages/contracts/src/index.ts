import labels from "../labels.ko.json";

export type { components, paths } from "./schema";

export const LABELS_KO = labels;

export type Verdict = keyof typeof labels.verdict;
export type Flag = keyof typeof labels.flag;
export type RunStatus = keyof typeof labels.run_status;
export type RunMode = keyof typeof labels.run_mode;
export type StepStatus = keyof typeof labels.step_status;
export type RuleStatus = keyof typeof labels.rule_status;
export type DecisionAction = keyof typeof labels.decision_action;
export type DocumentRole = keyof typeof labels.document_role;
export type TranslationStatus = keyof typeof labels.translation_status;
export type IngestStatus = keyof typeof labels.ingest_status;
export type ChecklistStatus = keyof typeof labels.checklist_status;
export type Role = keyof typeof labels.role;
