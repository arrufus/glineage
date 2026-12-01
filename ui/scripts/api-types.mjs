// Generate the interface's API types from the OpenAPI contract, or check that the committed types match it.
// The build runs the check, so the interface can't drift from the API without a failing build.
import { readFile, writeFile } from "node:fs/promises";
import openapiTS, { astToString } from "openapi-typescript";

const contract = new URL("../../contracts/openapi.yaml", import.meta.url);
const target = new URL("../src/api/schema.d.ts", import.meta.url);
const header = "// Generated from contracts/openapi.yaml by `npm run api-types`. Don't edit by hand.\n\n";
const generated = header + astToString(await openapiTS(contract));

if (process.argv.includes("--write")) {
  await writeFile(target, generated);
} else {
  const committed = await readFile(target, "utf8").catch(() => "");
  if (committed !== generated) {
    console.error("src/api/schema.d.ts is stale. Run `npm run api-types` and commit the result.");
    process.exit(1);
  }
}
