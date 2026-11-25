import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

it("colours the reports only with theme tokens, so light and dark both hold AA", () => {
  for (const file of readdirSync(__dirname).filter((f) => f.endsWith(".tsx") && !f.endsWith(".test.tsx"))) {
    expect(readFileSync(resolve(__dirname, file), "utf8"), file).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/);
  }
});
