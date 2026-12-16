// Fills `{name}` placeholders of a label from the dictionary. A missing value throws instead of leaving a hole.
export function fill(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, name: string) => {
    const value = values[name];
    if (value === undefined) throw new Error(`Missing label value: ${name}`);
    return String(value);
  });
}
