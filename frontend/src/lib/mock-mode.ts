// The literal env expression is what Next inlines at build time, so with the variable unset
// the dynamic import() guarded by it is dropped and no mock code ships (frontend/README.md).
export function isMockMode(): boolean {
  return process.env.NEXT_PUBLIC_API_MOCKING === "enabled";
}
