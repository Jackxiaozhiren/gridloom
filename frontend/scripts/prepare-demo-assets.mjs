import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";

const source = new URL("../node_modules/@duckdb/duckdb-wasm/dist/duckdb-eh.wasm", import.meta.url);
const bytes = readFileSync(source);
const chunkSize = 12 * 1024 * 1024;
const target = new URL("../public-demo/demo/wasm/", import.meta.url);
mkdirSync(target, { recursive: true });
for (const file of ["duckdb-eh.wasm.part0", "duckdb-eh.wasm.part1", "duckdb-eh.wasm.part2", "manifest.json"]) {
  rmSync(new URL(file, target), { force: true });
}
const parts = [];
for (let offset = 0, index = 0; offset < bytes.length; offset += chunkSize, index += 1) {
  const part = bytes.subarray(offset, Math.min(offset + chunkSize, bytes.length));
  const name = `duckdb-eh.wasm.part${index}`;
  writeFileSync(new URL(name, target), part);
  parts.push({ name, bytes: part.length, sha256: createHash("sha256").update(part).digest("hex") });
}
const manifest = {
  total_bytes: bytes.length,
  sha256: createHash("sha256").update(bytes).digest("hex"),
  parts,
};
writeFileSync(new URL("manifest.json", target), JSON.stringify(manifest, null, 2) + "\n");
console.log(`prepared ${parts.length} wasm parts, total ${bytes.length} bytes`);
