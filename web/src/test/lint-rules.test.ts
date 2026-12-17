import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

// The ban on raw HTML sinks (guide 11.4) must keep working, so it is tested.
async function lint(code: string) {
  const eslint = new ESLint({ cwd: process.cwd() });
  const [result] = await eslint.lintText(code, { filePath: "src/features/thread/Sample.tsx" });
  return result?.messages.map((m) => m.ruleId) ?? [];
}

describe("lint rules", () => {
  it("rejects dangerouslySetInnerHTML", async () => {
    const rules = await lint(`export const A = ({ h }: { h: string }) => <div dangerouslySetInnerHTML={{ __html: h }} />;`);
    expect(rules).toContain("react/no-danger");
    expect(rules).toContain("no-restricted-syntax");
  });

  it("rejects innerHTML assignment", async () => {
    const rules = await lint(`export function f(el: HTMLElement, h: string) { el.innerHTML = h; }`);
    expect(rules).toContain("no-restricted-syntax");
  });

  it("accepts plain text rendering", async () => {
    const rules = await lint(`export const A = ({ t }: { t: string }) => <p style={{ whiteSpace: "pre-wrap" }}>{t}</p>;`);
    expect(rules).toEqual([]);
  });
});
