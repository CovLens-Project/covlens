import { LABELS_KO } from "@covlens/contracts";

const EVENTS = LABELS_KO.audit_event as Record<string, string>;

// An event the dictionary has no words for is shown as its code, never dropped (05 §2.9).
export const eventLabel = (event: string): string => EVENTS[event] ?? event;

// system:<node> is the agent's own step, not a person.
export const isSystemActor = (actor: string): boolean => actor === "system" || actor.startsWith("system:");
