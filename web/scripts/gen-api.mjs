// Generates src/api/types.ts from ../docs/api/openapi.yaml.
//   npm run gen:api         write the file
//   npm run gen:api:check   fail if the file on disk differs (used in CI)
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";

const spec = new URL("../../docs/api/openapi.yaml", import.meta.url);
const target = fileURLToPath(new URL("../src/api/types.ts", import.meta.url));

const header = `/**
 * GENERATED from docs/api/openapi.yaml by \`npm run gen:api\`. Do not edit by hand.
 * Change the YAML (with the lead's sign-off) and regenerate.
 */

`;

const ast = await openapiTS(spec, { alphabetize: false, exportType: true });
const next = header + astToString(ast);

if (process.argv.includes("--check")) {
  let current = "";
  try {
    current = readFileSync(target, "utf8");
  } catch {
    // missing file counts as a difference
  }
  if (current !== next) {
    console.error("src/api/types.ts is out of date. Run `npm run gen:api` in web/.");
    process.exit(1);
  }
  console.log("src/api/types.ts is up to date.");
} else {
  writeFileSync(target, next);
  console.log("Wrote src/api/types.ts");
}
