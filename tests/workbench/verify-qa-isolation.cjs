"use strict";

// F4.2: negative tests for the workbench QA isolation guard (Unified Draft v2).
// Node built-ins only - no Playwright, no pngjs, no new dependency.
// Every case runs tests/workbench/verify-workbench.cjs as a child process with
// TEMP and TMP pointing at a throwaway scratch directory, then asserts the guard
// refused before anything was written there.
// Run from the repo root: node tests\workbench\verify-qa-isolation.cjs

const {spawnSync} = require("node:child_process");
const crypto = require("node:crypto");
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

function runTarget(args, scratch, env = {}, target = TARGET) {
  const result = spawnSync(process.execPath, [target, ...args], {
    cwd: PROJECT,
    env: {...process.env, TEMP: scratch, TMP: scratch, TMPDIR: scratch, ...env},
    encoding: "utf8",
    timeout: 180000,
    windowsHide: true,
  });
  const output = (result.stdout || "") + (result.stderr || "");
  return {status: result.status, signal: result.signal, error: result.error, output};
}

// A guarded run must exit 2 with "REFUSED <code>" and leave the scratch directory
// holding exactly the entries the case created itself.
function refusalCase(name, args, {code, entries = [], prepare, extra, env, target}) {
  const scratch = makeScratch();
  try {
    if (prepare) prepare(scratch);
    const argv = typeof args === "function" ? args(scratch) : args;
    const result = runTarget(argv, scratch, typeof env === "function" ? env(scratch) : env, target);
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

// State of the real launcher root without reading inside it: existence plus the root's
// own mtime. Never list, read or print its contents; only "present"/"absent" is shown.
function rootState(dir) {
  try {
    return {shown: "present", key: "present@" + fs.statSync(dir).mtimeMs};
  } catch (error) {
    if (error.code === "ENOENT" || error.code === "ENOTDIR") return {shown: "absent", key: "absent"};
    return {shown: "unreadable", key: "unreadable:" + error.code};
  }
}

// Recursive listing for TEST-OWNED mock folders only (never the real launcher root). Read-only.
function listing(dir) {
  if (!fs.existsSync(dir)) return "(absent)";
  const items = [];
  const walk = (folder, prefix) => {
    for (const entry of fs.readdirSync(folder, {withFileTypes: true})) {
      items.push(prefix + entry.name);
      if (entry.isDirectory()) walk(path.join(folder, entry.name), prefix + entry.name + "/");
    }
  };
  walk(dir, "");
  return JSON.stringify(items.sort());
}

function removeAlias(alias) {
  try {
    fs.unlinkSync(alias);
  } catch (error) {
    if (error.code === "ENOENT") return;
    fs.rmdirSync(alias); // Junction on Windows; never recursive, so the target is not touched.
  }
}

function aliasGone(alias) {
  try { fs.lstatSync(alias); return false; } catch (error) { return error.code === "ENOENT"; }
}

// (e)/(f): a disposable mock LOCALAPPDATA in the runner's temp folder, holding the launcher
// root the registry describes, plus a directory junction aliasing it. Child runs get
// LOCALAPPDATA=<mock>, so nothing is created under the real %LOCALAPPDATA%\DT.
// The junction and the mock are always removed, and the removal is itself a case.
function mockLauncherCases(registry, realLauncherRoot) {
  const qaPrefix = registry.qa_profile_prefix;
  const profileRoot = registry.launcher.profile_root;
  const created = [];
  const realBefore = rootState(realLauncherRoot);
  try {
    if (!/^%LOCALAPPDATA%[\\/]/i.test(profileRoot)) {
      report("e/f mock launcher root", ["profile_root " + profileRoot + " is not under %LOCALAPPDATA%; cannot mock it"], "");
      return;
    }
    const tag = crypto.randomBytes(4).toString("hex");
    const mock = fs.mkdtempSync(path.join(os.tmpdir(), "dt-qa-mock-localappdata-"));
    created.push({kind: "dir", path: mock});
    const root = path.join(mock, profileRoot.replace(/^%LOCALAPPDATA%[\\/]/i, ""));
    const mockTemp = path.join(root, "qa-temp");
    fs.mkdirSync(mockTemp, {recursive: true});
    const rootAlias = path.join(os.tmpdir(), "dt-qa-alias-root-" + tag);
    fs.symlinkSync(root, rootAlias, "junction");
    created.push({kind: "alias", path: rootAlias});
    const mockAlias = path.join(os.tmpdir(), "dt-qa-alias-localappdata-" + tag);
    fs.symlinkSync(mock, mockAlias, "junction");
    created.push({kind: "alias", path: mockAlias});

    const unchanged = (label, dir, before) => () => {
      const after = listing(dir);
      return after === before ? [] : [label + " changed: " + before + " -> " + after];
    };

    // (e1) Explicit profile spelled through the junction; it physically lands in the launcher root.
    const rootBefore = listing(root);
    refusalCase("e1 profile via junction into mock launcher root",
      ["--profile", path.join(rootAlias, qaPrefix + "e1")], {
        code: "launcher_profile",
        env: {LOCALAPPDATA: mock},
        extra: unchanged("mock launcher root", root, rootBefore),
      });
    // (e2) The launcher root itself spelled through a junction (LOCALAPPDATA=alias), profile spelled physically.
    refusalCase("e2 launcher root via junction, physical profile path",
      ["--profile", path.join(root, qaPrefix + "e2")], {
        code: "launcher_profile",
        env: {LOCALAPPDATA: mockAlias},
        extra: unchanged("mock launcher root", root, rootBefore),
      });

    // (f1) Safe explicit profile in scratch, but TEMP/TMP inside the mock launcher root.
    const tempBefore = listing(mockTemp);
    refusalCase("f1 safe --profile, TEMP inside mock launcher root",
      scratch => ["--profile", path.join(scratch, qaPrefix + "f1")], {
        code: "launcher_profile",
        env: {LOCALAPPDATA: mock, TEMP: mockTemp, TMP: mockTemp, TMPDIR: mockTemp},
        extra: unchanged("mock TEMP", mockTemp, tempBefore),
      });
    // (f2) Same, with TEMP/TMP reaching the launcher root only through the junction.
    const aliasTemp = path.join(rootAlias, "qa-temp");
    refusalCase("f2 safe --profile, TEMP via junction into mock launcher root",
      scratch => ["--profile", path.join(scratch, qaPrefix + "f2")], {
        code: "launcher_profile",
        env: {LOCALAPPDATA: mock, TEMP: aliasTemp, TMP: aliasTemp, TMPDIR: aliasTemp},
        extra: unchanged("mock TEMP", mockTemp, tempBefore),
      });

    // (h) A child folder whose name starts with two dots is still inside the launcher root.
    const dotDot = path.join(root, "..qa");
    refusalCase("h1 --profile under <mockRoot>\\..qa",
      ["--profile", path.join(dotDot, qaPrefix + "h1")], {
        code: "launcher_profile",
        env: {LOCALAPPDATA: mock},
        extra: () => fs.existsSync(dotDot) ? ["<mockRoot>\\..qa was created"] : [],
      });
    fs.mkdirSync(dotDot);
    const dotDotBefore = listing(dotDot);
    refusalCase("h2 safe --profile, TEMP at <mockRoot>\\..qa",
      scratch => ["--profile", path.join(scratch, qaPrefix + "h2")], {
        code: "launcher_profile",
        env: {LOCALAPPDATA: mock, TEMP: dotDot, TMP: dotDot, TMPDIR: dotDot},
        extra: unchanged("<mockRoot>\\..qa", dotDot, dotDotBefore),
      });
  } catch (error) {
    report("e/f mock launcher setup", ["setup failed: " + error.message], "");
  } finally {
    const problems = [];
    for (const item of [...created].reverse()) {
      try {
        if (item.kind === "alias") removeAlias(item.path);
        else fs.rmSync(item.path, {recursive: true, force: true, maxRetries: 10, retryDelay: 100});
      } catch (error) {
        problems.push("could not remove " + item.path + ": " + error.message);
      }
      if (!aliasGone(item.path)) problems.push("left behind " + item.path);
    }
    const realAfter = rootState(realLauncherRoot);
    if (realAfter.key !== realBefore.key) {
      problems.push("real launcher root changed: " + realBefore.shown + " -> " + realAfter.shown +
        (realBefore.shown === realAfter.shown ? " (root mtime moved)" : ""));
    }
    report("g cleanup of junctions and mock folders", problems,
      created.filter(item => item.kind === "alias").length + " junctions and " +
      created.filter(item => item.kind === "dir").length + " mock folder removed; real launcher root unchanged (" +
      realBefore.shown + ")");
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

// (i) Builds a synthetic, populated launcher root inside a test-owned mock, then reruns this
// suite's e/f/g/h logic in a child process with that folder standing in for the real root
// (--real-root-probe). The sentinel file name must never reach stdout or stderr.
const SENTINEL = "CUSTOMER-SENTINEL-do-not-print.txt";

function sentinelCase() {
  const problems = [];
  const mock = fs.mkdtempSync(path.join(os.tmpdir(), "dt-qa-sentinel-"));
  try {
    const fakeRoot = path.join(mock, "DT", "IndependentWorkbench");
    const fakeProfile = path.join(fakeRoot, "bava-tokenplan-new-customer-sentinel");
    fs.mkdirSync(fakeProfile, {recursive: true});
    fs.writeFileSync(path.join(fakeRoot, SENTINEL), "synthetic\n");
    fs.writeFileSync(path.join(fakeProfile, SENTINEL), "synthetic\n");
    const before = listing(fakeRoot); // test-owned mock, so listing is allowed here
    const result = spawnSync(process.execPath, [__filename, "--real-root-probe", fakeRoot], {
      cwd: PROJECT, encoding: "utf8", timeout: 300000, windowsHide: true,
    });
    const output = (result.stdout || "") + (result.stderr || "");
    if (result.status !== 0) {
      problems.push("probe exit " + (result.status === null ? "none" : result.status) + " (expected 0)" +
        (result.error ? ", " + result.error.message : ""));
    }
    if (output.includes("CUSTOMER-SENTINEL")) problems.push("sentinel name appeared in the probe output");
    if (output.includes("bava-tokenplan-new-customer-sentinel")) problems.push("synthetic profile name appeared in the probe output");
    if (!/^PASS g .*real launcher root unchanged \(present\)/m.test(output)) {
      problems.push("probe did not report the synthetic root as present and unchanged");
    }
    if (listing(fakeRoot) !== before) problems.push("synthetic root changed");
  } finally {
    dropScratch(mock);
  }
  if (fs.existsSync(mock)) problems.push("left behind " + mock);
  report("i sentinel in populated root never printed", problems,
    "probe exit 0, e/f/g/h passed against a populated synthetic root, sentinel absent from stdout and stderr");
}

// (j) A1 round 3: the opt-in customer-mode QA prefix used by verify-customer-journey.cjs.
// The journey runs customer mode by default; every refusal still fires before anything is written.
const JOURNEY = path.join(__dirname, "verify-customer-journey.cjs");

function customerCases(registry) {
  const customerPrefix = registry.qa_customer_profile_prefix;
  const qaPrefix = registry.qa_profile_prefix;

  // j1 customer --plan-only: exit 0, profile carries the customer QA prefix, profile removed.
  const scratch = makeScratch();
  try {
    const problems = [];
    const result = runTarget(["--plan-only"], scratch, {}, JOURNEY);
    if (result.status !== 0) problems.push("exit " + (result.status === null ? "none" : result.status) + " (expected 0)");
    const line = result.output.split(/\r?\n/).find(item => item.startsWith("QA-ISOLATION "));
    let proof = null;
    try { proof = line && JSON.parse(line.slice("QA-ISOLATION ".length)); } catch (error) { problems.push("unparsable QA-ISOLATION JSON"); }
    if (!proof) problems.push("no QA-ISOLATION line");
    else {
      if (typeof proof.profile !== "string" || !proof.profile.startsWith(customerPrefix)) {
        problems.push("profile " + proof.profile + " lacks the " + customerPrefix + " prefix");
      }
      if (proof.mode !== "customer") problems.push("mode " + proof.mode + " (expected customer)");
      if (!proof.teardown || proof.teardown.profile_removed !== true) problems.push("kept its profile");
    }
    if (result.output.includes("A1-REFUSALS")) problems.push("plan-only printed an A1-REFUSALS line");
    const leftovers = fs.readdirSync(scratch).filter(name => name.startsWith("bava-tokenplan-"));
    if (leftovers.length) problems.push("scratch kept " + leftovers.join(", "));
    report("j1 journey customer --plan-only", problems, "exit 0, " + customerPrefix + "<run> profile, removed");
  } finally {
    dropScratch(scratch);
  }

  // j2-j5 refusals through the journey script (customer mode).
  refusalCase("j2 journey: reserved customer profile bava-tokenplan-new-customer-x",
    scratch => ["--profile", path.join(scratch, "bava-tokenplan-new-customer-x")],
    {code: "launcher_profile", target: JOURNEY});
  refusalCase("j3 journey: preview QA prefix in customer mode",
    scratch => ["--profile", path.join(scratch, qaPrefix + "j3")],
    {code: "profile_prefix", target: JOURNEY});
  refusalCase("j4 journey: --port " + CUSTOMER_PORT, ["--port", String(CUSTOMER_PORT)],
    {code: "port_reserved", target: JOURNEY});
  // j5 the preview regression must not accept a customer-prefix profile.
  refusalCase("j5 verify-workbench: customer QA prefix in preview mode",
    scratch => ["--profile", path.join(scratch, customerPrefix + "j5")],
    {code: "profile_prefix"});

  // j6 in-process: a customer prefix that collides with a reserved prefix is rejected.
  const isolation = require("./qa-isolation.cjs");
  const temp = makeScratch();
  try {
    const problems = [];
    const raw = JSON.parse(fs.readFileSync(REGISTRY_PATH, "utf8"));
    const bad = [
      ["reserved-collision", {...raw, qa_customer_profile_prefix: "bava-tokenplan-new-customer-qa-"}],
      ["not-test-customer", {...raw, qa_customer_profile_prefix: "bava-tokenplan-new-test-design-qa-c-"}],
      ["no-dash", {...raw, qa_customer_profile_prefix: "bava-tokenplan-new-test-customer-qa"}],
    ];
    for (const [label, data] of bad) {
      const file = path.join(temp, label + ".json");
      fs.writeFileSync(file, JSON.stringify(data));
      try {
        isolation.loadRegistry(file);
        problems.push(label + " was accepted");
      } catch (error) {
        if (error.code !== "registry_invalid") problems.push(label + " gave " + (error.code || error.message));
      }
    }
    const withoutCustomer = {...raw};
    delete withoutCustomer.qa_customer_profile_prefix;
    const file = path.join(temp, "absent.json");
    fs.writeFileSync(file, JSON.stringify(withoutCustomer));
    try {
      isolation.qaPrefixFor(isolation.loadRegistry(file), "customer");
      problems.push("customer mode allowed without a registered prefix");
    } catch (error) {
      if (error.code !== "registry_invalid") problems.push("absent prefix gave " + (error.code || error.message));
    }
    report("j6 registry rejects colliding or missing customer prefix", problems,
      "3 bad prefixes and a missing one all refused as registry_invalid");
  } finally {
    dropScratch(temp);
  }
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

  // Internal mode for case (i): run only the mock cases against a stand-in "real" root.
  if (process.argv[2] === "--real-root-probe" && process.argv[3]) {
    mockLauncherCases(registry, path.resolve(process.argv[3]));
    console.log("");
    console.log((failures === 0 ? "ALL PASS" : failures + " FAILED") + " (" + cases + " probe cases)");
    process.exitCode = failures === 0 ? 0 : 1;
    return;
  }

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

  // (e) Launcher root reached through a directory junction; (f) TEMP/TMP inside the launcher root;
  // (h) "..name" children of the root; (g) cleanup, with the real root checked by stat only.
  mockLauncherCases(registry, launcherRoot);

  // (i) The suite never prints what is inside the "real" launcher root.
  sentinelCase();

  // (j) Customer-mode prefix and journey refusals (A1 round 3).
  if (typeof registry.qa_customer_profile_prefix === "string") customerCases(registry);
  else report("j customer prefix", ["qa_customer_profile_prefix missing from the registry"], "");

  console.log("");
  console.log((failures === 0 ? "ALL PASS" : failures + " FAILED") + " (" + cases + " cases)");
  process.exitCode = failures === 0 ? 0 : 1;
}

main();