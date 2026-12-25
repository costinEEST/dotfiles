#!/usr/bin/env node
// Writes offline-files.json: every file to save, with its size and hash. Copy this script into the site's repository,
// and run it after each change, before you publish. It has no dependencies.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join } from "node:path";
import { parseArgs } from "node:util";

const TYPES =
  "html,css,js,json,svg,png,jpg,jpeg,gif,webp,avif,ico,woff2,mp3,m4a,wav,webmanifest";
const USAGE = `Usage: build-offline-list.mjs [options] FOLDER

  FOLDER           the folder that is published, with index.html, sw.js and offline.js in it
  --types a,b,c    file types to save. Default: ${TYPES}
  --exclude NAME   a file or folder to leave out, relative to FOLDER. You can repeat it.
  --dry-run        only print the size and the largest files, to see what a site would need
  --check          change nothing, and fail if offline-files.json is out of date. For CI.`;

let args;
try {
  args = parseArgs({
    allowPositionals: true,
    options: {
      types: {
        type: "string",
        default: TYPES,
      },
      exclude: { type: "string", multiple: true, default: [] },
      check: { type: "boolean" },
      "dry-run": { type: "boolean" },
      help: { type: "boolean" },
    },
  });
} catch (e) {
  console.error(`${e.message}\n\n${USAGE}`);
  process.exit(2);
}
const { values: opt, positionals } = args;
if (opt.help || positionals.length !== 1) {
  console.log(USAGE);
  process.exit(opt.help ? 0 : 2);
}

const [folder] = positionals;
const target = join(folder, "offline-files.json");
const types = new Set(opt.types.split(",").map((type) => `.${type.trim()}`));
// The worker and the list must always come from the internet, or a site could never change them.
const never = new Set([
  "sw.js",
  "offline-files.json",
  ...opt.exclude.map((name) => name.replace(/\/+$/, "")),
]);

const files = [];
const walk = (path) => {
  for (const entry of readdirSync(join(folder, path), {
    withFileTypes: true,
  })) {
    const name = path ? `${path}/${entry.name}` : entry.name;
    if (
      entry.name.startsWith(".") ||
      entry.name === "node_modules" ||
      never.has(name)
    )
      continue;
    if (entry.isDirectory()) walk(name);
    else if (entry.isFile() && types.has(extname(name).toLowerCase())) {
      const content = readFileSync(join(folder, name));
      files.push({
        url: encodeURI(name).replace(/[?#]/g, encodeURIComponent),
        bytes: content.length,
        hash: createHash("sha256").update(content).digest("hex"),
      });
    }
  }
};
walk("");
files.sort((a, b) => (a.url < b.url ? -1 : 1));
if (!files.some(({ url }) => url === "index.html")) {
  console.error(`${folder} has no index.html. Is it the published folder?`);
  process.exit(2);
}

const version = createHash("sha256")
  .update(JSON.stringify(files))
  .digest("hex")
  .slice(0, 16);
const bytes = files.reduce((total, file) => total + file.bytes, 0);
const text = `${JSON.stringify({ version, bytes, files }, null, 1)}\n`;
if (opt.check) {
  let current;
  try {
    current = readFileSync(target, "utf8");
  } catch {}
  // Compare the data, so that a formatter may change the layout of the file.
  const data = (json) => JSON.stringify(JSON.parse(json || "null"));
  if (data(current) !== data(text)) {
    console.error(`${target} is out of date. Run this script without --check.`);
    process.exit(1);
  }
  console.log(`${target} is up to date.`);
} else {
  if (!opt["dry-run"]) writeFileSync(target, text);
  console.log(
    `${target}: ${files.length} files, ${(bytes / 1e6).toFixed(1)} MB`,
  );
  for (const file of [...files].sort((a, b) => b.bytes - a.bytes).slice(0, 5))
    console.log(`  ${(file.bytes / 1e6).toFixed(2)} MB  ${file.url}`);
}
