import { cp, rm } from "node:fs/promises";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = fileURLToPath(new URL(".", import.meta.url));
const rootDir = resolve(__dirname, "..");
const frontendDir = resolve(rootDir, "frontend");
const publicDir = resolve(rootDir, "public");

await rm(publicDir, { recursive: true, force: true });
await cp(frontendDir, publicDir, { recursive: true });
console.log("Synced frontend/ to public/");
