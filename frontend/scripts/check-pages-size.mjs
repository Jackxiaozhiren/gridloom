import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const root = process.argv[2] ?? "dist-demo";
const limit = 25 * 1024 * 1024;
let max = { path: "", bytes: 0 };
const walk = (directory) => {
  for (const entry of readdirSync(directory)) {
    const path = join(directory, entry);
    const stats = statSync(path);
    if (stats.isDirectory()) walk(path);
    else if (stats.size > max.bytes) max = { path, bytes: stats.size };
  }
};
walk(root);
console.log(`max file: ${max.path} ${max.bytes} bytes (${(max.bytes / 1024 / 1024).toFixed(2)} MiB)`);
if (max.bytes > limit) {
  console.error(`Cloudflare Pages limit exceeded: ${max.path}`);
  process.exit(1);
}
