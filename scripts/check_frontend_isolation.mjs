#!/usr/bin/env node
// R9.8: a build of one frontend exits 0 with the other frontend's directory absent.
// For each app, copy it plus the shared packages (not the other app) into a temp
// workspace, install from the npm registry, and run that app's build there.
// Each app lives in apps/<app>/web. Usage: node scripts/check_frontend_isolation.mjs [zogo-cloud|zogo-home ...]
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const allApps = readdirSync(join(root, "apps"), { withFileTypes: true })
  .filter((entry) => entry.isDirectory() && existsSync(join(root, "apps", entry.name, "web", "package.json")))
  .map((entry) => entry.name);
const targets = process.argv.length > 2 ? process.argv.slice(2) : allApps;
const skipNames = new Set(["node_modules", "dist", ".env", ".env.local"]);
const copyFilter = (source) => !skipNames.has(source.split(/[\\/]/).pop());

function run(command, args, cwd) {
  const result = spawnSync(command, args, { cwd, stdio: "inherit", shell: process.platform === "win32" });
  return result.status ?? 1;
}

let failed = false;
for (const app of targets) {
  const work = mkdtempSync(join(tmpdir(), `zogo-isolation-${app}-`));
  try {
    for (const file of ["package.json", "tsconfig.base.json"]) cpSync(join(root, file), join(work, file));
    writeFileSync(
      join(work, "pnpm-workspace.yaml"),
      `packages:\n  - "apps/${app}/web"\n  - "skeleton/packages/contracts"\n  - "skeleton/packages/ui"\n`,
    );
    for (const dir of ["skeleton/packages/contracts", "skeleton/packages/ui", `apps/${app}/web`]) {
      cpSync(join(root, dir), join(work, dir), { recursive: true, filter: copyFilter });
    }
    const others = allApps.filter((name) => name !== app);
    for (const other of others) {
      if (existsSync(join(work, "apps", other))) throw new Error(`${other} unexpectedly present`);
    }
    console.log(`\n== ${app}: build without ${others.join(", ") || "(no other app)"} in ${work}`);
    const install = run("pnpm", ["install", "--no-frozen-lockfile"], work);
    const pkg = JSON.parse(readFileSync(join(root, "apps", app, "web", "package.json"), "utf8")).name;
    const build = install === 0 ? run("pnpm", ["--filter", pkg, "build"], work) : install;
    const built = existsSync(join(work, "apps", app, "web", "dist", "index.html"));
    if (build !== 0 || !built) {
      console.error(`FAIL ${app}: exit ${build}, dist/index.html ${built ? "present" : "missing"}`);
      failed = true;
    } else {
      console.log(`PASS ${app}`);
    }
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}
process.exit(failed ? 1 : 0);
