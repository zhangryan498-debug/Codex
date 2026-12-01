"use strict";

// F4.2: negative tests for the workbench QA isolation guard (Unified Draft v2).
// Node built-ins only - no Playwright, no pngjs, no new dependency.
// Every case runs tests/workbench/verify-workbench.cjs as a child process with
// TEMP and TMP pointing at a throwaway scratch directory, then asserts the guard
// refused before anything was written there.
// Run from the repo root: node tests\workbench\verify-qa-isolation.cjs

const {spawnSync} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const PROJECT = path.resolve(__dirname, "..", "..");
const TARGET = path.join(__dirname, "verify-workbench.cjs");
const REGISTRY_PATH = path.join(PROJECT, "tools", "dt-client-poster-mvp", "workbench-defaults.json");
const CUSTOMER_PORT = 8788; // Case (a): the ordinary customer workspace stays read-only for QA.

let cases = 0;
let failures = 0;

function report(name, problems, passLine) {
  cases++;
  if (problems.length) {
    failures++;
    console.log("FAIL " + name + " | " + problems.join("; "));
    return;
  }
  console.log("PASS " + name + " | " + passLine);
}

function makeScratch() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "dt-qa-isolation-"));
}

function dropScratch(dir) {
  try {
    fs.rmSync(dir, {recursive: true, force: true, maxRetries: 10, retryDelay: 100});
  } catch (error) {
    console.log("WARN cleanup left " + dir + ": " + error.message);
  }
}

function runTarget(args, scratch) {
  const result = spawnSync(process.execPath, [TARGET, ...args], {
    cwd: PROJECT,
    env: {...process.env, TEMP: scratch, TMP: scratch, TMPDIR: scratch},
    encoding: "utf8",
    timeout: 180000,
    windowsHide: true,
  });
  const output = (result.stdout || "") + (result.stderr || "");
  return {status: result.status, signal: result.signal, error: result.error, output};
}

// A guarded run must exit 2 with "REFUSED <code>" and leave the scratch directory
// holding exactly the entries the case created itself.
function refusalCase(name, args, {code, entries = [], prepare, extra}) {
  const scratch = makeScratch();
  try {
    if (prepare) prepare(scratch);
    const argv = typeof args === "function" ? args(scratch) : args;
    const result = runTarget(argv, scratch);
    const seen = fs.readdirSync(scratch).sort();
    const want = [...entries].sort();
    const problems = [];
    if (result.status !== 2) {
      problems.push("exit " + (result.status === null ? "none" : result.status) + " (expected 2)" +
        (result.signal ? ", signal " + result.signal : "") +
        (result.error ? ", " + result.error.message : ""));
    }
    if (!result.output.includes("REFUSED " + code)) {
      problems.push('output lacks "REFUSED ' + code + '"');
    }
    if (JSON.stringify(seen) !== JSON.stringify(want)) {
      problems.push("scratch holds " + JSON.stringify(seen) + " (expected " + JSON.stringify(want) + ")");
    }
    if (extra) problems.push(...extra(scratch));
    report(name, problems, "exit 2, REFUSED " + code + ", nothing written");
  } finally {
    dropScratch(scratch);
  }
}

// Two --plan-only runs must allocate a different free port and a different fresh
// profile each time, remove those profiles, and leave no profile behind.
function planCase(registry) {
  const scratch = makeScratch();
  const problems = [];
  try {
    const proofs = [];
    for (const index of [0, 1]) {
      const label = "run " + (index + 1);
      const result = runTarget(["--plan-only"], scratch);
      if (result.status !== 0) {
        problems.push(label + " exit " + (result.status === null ? "none" : result.status) + " (expected 0)" +
          (result.error ? ", " + result.error.message : ""));
      }
      const line = result.output.split(/\r?\n/).find(item => item.startsWith("QA-ISOLATION "));
      if (!line) {
        problems.push(label + " printed no QA-ISOLATION line");
        continue;
      }
      try {
        proofs.push({label, proof: JSON.parse(line.slice("QA-ISOLATION ".length))});
      } catch (error) {
        problems.push(label + " unparsable QA-ISOLATION JSON: " + error.message);
      }
    }
    if (proofs.length === 2) {
      const [first, second] = proofs;
      const qaPrefix = registry.qa_profile_prefix;
      const launcherProfile = registry.launcher.default_profile_name;
      for (const {label, proof} of proofs) {
        if (typeof proof.profile !== "string" || !proof.profile) {
          problems.push(label + " has no profile name");
        } else {
          if (!proof.profile.startsWith(qaPrefix)) {
            problems.push(label + " profile " + proof.profile + " lacks the " + qaPrefix + " prefix");
          }
          if (proof.profile.startsWith(launcherProfile)) {
            problems.push(label + " profile " + proof.profile + " looks like the launcher profile");
          }
        }
        if (!Number.isInteger(proof.port) || proof.port <= 0) problems.push(label + " has no allocated port");
        if (!proof.teardown || proof.teardown.profile_removed !== true) {
          problems.push(label + " kept its profile: " + JSON.stringify(proof.teardown));
        }
      }
      if (first.proof.port === second.proof.port) problems.push("both runs chose port " + first.proof.port);
      if (first.proof.profile === second.proof.profile) problems.push("both runs chose profile " + first.proof.profile);
    }
    const leftovers = fs.readdirSync(scratch).filter(name => name.startsWith("bava-tokenplan-"));
    if (leftovers.length) problems.push("scratch kept " + leftovers.join(", "));
    report("c two --plan-only runs", problems, "exit 0 twice, distinct free port and fresh profile, both removed");
  } finally {
    dropScratch(scratch);
  }
}

function loadRegistry() {
  const raw = JSON.parse(fs.readFileSync(REGISTRY_PATH, "utf8"));
  const problems = [];
  if (!Array.isArray(raw.reserved_ports) || !raw.reserved_ports.includes(CUSTOMER_PORT)) {
    problems.push("reserved_ports must list " + CUSTOMER_PORT);
  }
  if (typeof raw.qa_profile_prefix !== "string" || !raw.qa_profile_prefix) problems.push("qa_profile_prefix missing");
  if (!raw.launcher || typeof raw.launcher.profile_root !== "string" ||
    typeof raw.launcher.default_profile_name !== "string") {
    problems.push("launcher profile_root/default_profile_name missing");
  }
  if (problems.length) throw new Error(problems.join("; "));
  return raw;
}

function main() {
  let registry;
  try {
    registry = loadRegistry();
  } catch (error) {
    report("registry", ["cannot use " + REGISTRY_PATH + ": " + error.message], "");
    console.log("");
    console.log(failures + " OF " + cases + " FAILED");
    process.exitCode = 1;
    return;
  }

  const localAppData = process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
  const expand = value => value.replace(/%([A-Za-z_][A-Za-z0-9_]*)%/g, (whole, name) => {
    if (name.toUpperCase() === "LOCALAPPDATA") return localAppData;
    return Object.prototype.hasOwnProperty.call(process.env, name) ? process.env[name] : whole;
  });
  const launcherRoot = expand(registry.launcher.profile_root);
  const launcherProfile = registry.launcher.default_profile_name;
  const qaPrefix = registry.qa_profile_prefix;

  // (a) The reserved customer port, as an option and as the former positional URL.
  refusalCase("a1 --port " + CUSTOMER_PORT, ["--port", String(CUSTOMER_PORT)], {code: "port_reserved"});
  refusalCase("a2 positional http://127.0.0.1:" + CUSTOMER_PORT,
    ["http://127.0.0.1:" + CUSTOMER_PORT], {code: "port_reserved"});

  // (b) Launcher, customer, reused and wrongly prefixed profiles.
  // b1 only builds the path string; the launcher folder is never created or read.
  refusalCase("b1 launcher profile folder", ["--profile", path.join(launcherRoot, launcherProfile)],
    {code: "launcher_profile"});
  refusalCase("b2 launcher profile name in scratch", scratch => ["--profile", path.join(scratch, launcherProfile)],
    {code: "launcher_profile"});
  refusalCase("b3 customer profile in scratch", scratch => ["--profile", path.join(scratch, "bava-tokenplan-new-customer-x")],
    {code: "launcher_profile"});
  const reused = qaPrefix + "reused";
  refusalCase("b4 reused QA profile", scratch => ["--profile", path.join(scratch, reused)], {
    code: "profile_reused",
    entries: [reused],
    prepare: scratch => fs.mkdirSync(path.join(scratch, reused)),
    extra: scratch => {
      const inside = fs.readdirSync(path.join(scratch, reused));
      return inside.length ? ["reused profile gained " + inside.join(", ")] : [];
    },
  });
  refusalCase("b5 wrong profile prefix", scratch => ["--profile", path.join(scratch, "other-name")],
    {code: "profile_prefix"});

  // (c) Two plan-only runs.
  planCase(registry);

  // (d) Every other reserved port, read from the registry rather than hard-coded.
  for (const port of registry.reserved_ports.filter(item => item !== CUSTOMER_PORT)) {
    refusalCase("d reserved port " + port, ["--port", String(port)], {code: "port_reserved"});
  }

  console.log("");
  console.log((failures === 0 ? "ALL PASS" : failures + " FAILED") + " (" + cases + " cases)");
  process.exitCode = failures === 0 ? 0 : 1;
}

main();