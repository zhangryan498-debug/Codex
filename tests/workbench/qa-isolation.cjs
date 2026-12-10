"use strict";

// Port and profile isolation for workbench QA runs (Unified Draft v2, F4).
// Every check here only reads. Callers must finish refuseUnsafe() before their first write.

const {spawn} = require("node:child_process");
const {randomInt} = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");

const PROJECT = path.resolve(__dirname, "..", "..");
const REGISTRY_PATH = path.join(PROJECT, "tools", "dt-client-poster-mvp", "workbench-defaults.json");
const SERVER_PATH = path.join(PROJECT, "tools", "dt-client-poster-mvp", "server.py");
const ENGINE_PATH = path.join(PROJECT, "tools", "psd-engine", "engine.cjs");
const caseless = process.platform === "win32";
const cancelStart = Symbol("cancelStart");

class IsolationRefused extends Error {
  constructor(code, message) {
    super(message);
    this.name = "IsolationRefused";
    this.code = code;
  }
}

function refuse(code, message) {
  throw new IsolationRefused(code, message);
}

function expandEnv(value) {
  return value.replace(/%([A-Za-z_][A-Za-z0-9_]*)%/g, (_, name) => {
    if (process.env[name]) return process.env[name];
    if (name.toUpperCase() === "LOCALAPPDATA") return path.join(os.homedir(), "AppData", "Local");
    refuse("registry_invalid", "The reserved registry uses an unknown variable %" + name + "%.");
  });
}

function loadRegistry(file = REGISTRY_PATH) {
  let raw;
  try {
    raw = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch (error) {
    refuse("registry_invalid", "Cannot read the reserved workbench registry " + file + ": " + error.message);
  }
  const ports = raw.reserved_ports;
  const prefixes = raw.reserved_profile_prefixes;
  const qa = raw.qa_profile_prefix;
  // Optional: QA prefix for opt-in customer-mode runs. The server only accepts customer mode on
  // names starting with "bava-tokenplan-new-test-customer-" (server.py main()).
  const customer = raw.qa_customer_profile_prefix;
  const apart = (a, b) => !a.startsWith(b) && !b.startsWith(a);
  const valid = raw.schema === "dt-workbench-defaults-v1" &&
    Array.isArray(ports) && ports.every(port => Number.isInteger(port) && port > 0 && port <= 65535) &&
    ports.includes(8788) && Object.keys(raw.protected_ports || {}).every(port => ports.includes(Number(port))) &&
    Array.isArray(prefixes) && prefixes.length && prefixes.every(item => typeof item === "string" && item) &&
    typeof qa === "string" && qa.endsWith("-") &&
    prefixes.every(item => apart(qa, item)) &&
    (customer === undefined || (typeof customer === "string" && customer.endsWith("-") &&
      customer.startsWith("bava-tokenplan-new-test-customer-") && apart(customer, qa) &&
      prefixes.every(item => apart(customer, item)))) &&
    typeof raw.launcher?.profile_root === "string" && typeof raw.launcher?.default_profile_name === "string" &&
    prefixes.some(item => raw.launcher.default_profile_name.startsWith(item));
  if (!valid) refuse("registry_invalid", "The reserved workbench registry is incomplete or contradicts itself.");
  return Object.freeze({
    qaCustomerPrefix: customer === undefined ? null : customer,
    reservedPorts: Object.freeze([...ports]),
    protectedPorts: Object.freeze({...raw.protected_ports}),
    launcherRoot: path.resolve(expandEnv(raw.launcher.profile_root)),
    launcherProfile: raw.launcher.default_profile_name,
    reservedPrefixes: Object.freeze([...prefixes]),
    qaPrefix: qa,
  });
}

function same(a, b) {
  return caseless ? a.toLowerCase() === b.toLowerCase() : a === b;
}

function inside(child, parent) {
  const relative = path.relative(caseless ? parent.toLowerCase() : parent, caseless ? child.toLowerCase() : child);
  // Whole path components only: "..qa" is a child folder, ".." or "..\x" is outside.
  return relative === "" ||
    (relative !== ".." && !relative.startsWith(".." + path.sep) && !path.isAbsolute(relative));
}

// Physical spelling of a path that may not exist yet: resolve the nearest existing
// ancestor through junctions, symlinks and subst drives, then re-append the rest.
// Read-only. Anything other than "does not exist" fails closed.
function physical(target) {
  const full = path.resolve(target);
  const rest = [];
  let current = full;
  for (;;) {
    try {
      return path.join(fs.realpathSync.native(current), ...rest);
    } catch (error) {
      if (error.code !== "ENOENT" && error.code !== "ENOTDIR") {
        refuse("path_unresolved", "Cannot resolve " + current + " to its physical location (" + error.code + "). Nothing was written.");
      }
      const parent = path.dirname(current);
      if (parent === current) return full;
      rest.unshift(path.basename(current));
      current = parent;
    }
  }
}

// True when dir, by spelling or by physical location, is the launcher root or inside it
// (and, with containing, also when dir would contain the root).
function touchesLauncher(dir, registry, containing = true) {
  const roots = [registry.launcherRoot, physical(registry.launcherRoot)];
  const forms = [path.resolve(dir), physical(dir)];
  return forms.some(form => roots.some(root => inside(form, root) || (containing && inside(root, form))));
}

function checkPort(port, registry) {
  if (!Number.isInteger(port) || port < 0 || port > 65535) refuse("port_invalid", "Use a port from 1 to 65535, or 0 for a free one.");
  if (registry.reservedPorts.includes(port)) {
    const use = registry.protectedPorts[String(port)];
    refuse("port_reserved", "Port " + port + " is reserved" + (use ? " (" + use + ")" : " for a workbench") +
      ". QA runs use a new throwaway port; nothing was written.");
  }
  return port;
}

// kind "preview" (default) or "customer": which QA prefix this run's profile must carry.
function qaPrefixFor(registry, kind = "preview") {
  if (kind === "preview") return registry.qaPrefix;
  if (kind === "customer" && registry.qaCustomerPrefix) return registry.qaCustomerPrefix;
  refuse("registry_invalid", "No QA profile prefix is registered for " + kind + " mode. Nothing was written.");
}

function checkProfile(dir, registry, kind = "preview") {
  const qaPrefix = qaPrefixFor(registry, kind);
  const full = path.resolve(dir);
  const name = path.basename(full);
  if (touchesLauncher(full, registry)) {
    refuse("launcher_profile", "Profiles under " + registry.launcherRoot + " (or an alias of it) belong to the launcher. Nothing was written.");
  }
  const reserved = registry.reservedPrefixes.find(prefix => (caseless ? name.toLowerCase() : name).startsWith(caseless ? prefix.toLowerCase() : prefix));
  if (reserved || same(name, registry.launcherProfile)) {
    refuse("launcher_profile", "Profile name " + name + " is a launcher or customer profile. Nothing was written.");
  }
  if (!name.startsWith(qaPrefix)) {
    refuse("profile_prefix", "QA profiles must be named " + qaPrefix + "<run>. Nothing was written.");
  }
  if (fs.existsSync(full)) {
    refuse("profile_reused", "Profile " + full + " already exists. Each run needs a new profile; nothing was written.");
  }
  return full;
}

function parseArgs(argv) {
  const options = {port: 0, profile: null, mode: "full"};
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    const value = () => {
      if (i + 1 >= argv.length) refuse("usage", arg + " needs a value.");
      return argv[++i];
    };
    if (arg === "--port") {
      const text = value();
      if (!/^\d+$/.test(text)) refuse("port_invalid", "Use a numeric port.");
      options.port = Number(text);
    } else if (arg === "--profile") {
      options.profile = value();
    } else if (arg === "--plan-only") {
      options.mode = "plan";
    } else if (arg === "--isolation-only") {
      options.mode = "isolation";
    } else if (!arg.startsWith("--")) {
      // Former usage: a URL of a server the script did not start. Refuse it, 8788 first.
      let target = null;
      try { target = new URL(arg); } catch {}
      const port = target && (target.port ? Number(target.port) : target.protocol === "http:" ? 80 : 443);
      if (port !== null) checkPort(port, loadRegistry());
      refuse("external_target", "The script now starts its own throwaway server. Remove the URL; use --port or --profile only.");
    } else {
      refuse("usage", "Unknown option " + arg + ".");
    }
  }
  return options;
}

// Read-only gate. Returns the checked plan; throws IsolationRefused before anything is written.
// profileKind "customer" is opt-in (verify-customer-journey.cjs); every other caller stays "preview".
function refuseUnsafe(argv, registryFile, {profileKind = "preview"} = {}) {
  const registry = loadRegistry(registryFile);
  const options = parseArgs(argv);
  checkPort(options.port, registry);
  qaPrefixFor(registry, profileKind);
  const profile = options.profile === null ? null : checkProfile(options.profile, registry, profileKind);
  // Every run writes its receipt folder (and, without --profile, its profile) under temp,
  // so the physical temp folder is checked whatever --profile says.
  const temp = os.tmpdir();
  if (touchesLauncher(temp, registry, false)) {
    refuse("launcher_profile", "The temp folder " + temp + " is inside the launcher profile root " +
      registry.launcherRoot + ". Point TEMP/TMP elsewhere; nothing was written.");
  }
  return {registry, options, profile, profileKind};
}

function createProfile(plan, runTag) {
  const {registry} = plan;
  let dir;
  if (plan.profile) {
    fs.mkdirSync(plan.profile);
    dir = plan.profile;
  } else {
    dir = fs.mkdtempSync(path.join(os.tmpdir(), qaPrefixFor(registry, plan.profileKind) + runTag + "-"));
  }
  return {dir, name: path.basename(dir), owned: true};
}

function selectPort(registry) {
  // The OS dynamic range can include protected ports. Pick an explicit port before any bind.
  for (let attempt = 0; attempt < 16; attempt++) {
    const port = randomInt(49152, 65536);
    if (!registry.reservedPorts.includes(port)) return port;
  }
  refuse("port_unavailable", "Could not select a non-reserved QA port.");
}

async function freePort(registry) {
  for (let attempt = 0; attempt < 16; attempt++) {
    const port = selectPort(registry);
    try {
      await new Promise((resolve, reject) => {
        const probe = net.createServer();
        probe.unref();
        probe.once("error", reject);
        probe.listen({host: "127.0.0.1", port, exclusive: true}, () => {
          probe.close(error => error ? reject(error) : resolve());
        });
      });
      return port;
    } catch (error) {
      if (error.code !== "EADDRINUSE" && error.code !== "EACCES") throw error;
    }
  }
  refuse("port_unavailable", "Could not bind a non-reserved QA port.");
}

function projectPython() {
  if (process.env.DT_POSTER_PYTHON) return process.env.DT_POSTER_PYTHON;
  return process.platform === "win32"
    ? path.join(PROJECT, ".venv", "Scripts", "python.exe")
    : path.join(PROJECT, ".venv", "bin", "python");
}

function requireServerInputs() {
  const python = projectPython();
  for (const [what, file] of [["project Python", python], ["server", SERVER_PATH], ["PSD engine", ENGINE_PATH]]) {
    if (!fs.existsSync(file)) refuse("runtime_missing", "Missing " + what + " at " + file + ". Restore it or set DT_POSTER_PYTHON.");
  }
  return python;
}

// Loopback stand-in origin for customer mode: exact http://127.0.0.1:<port>, never a reserved port.
function standInOrigin(value, registry) {
  let parsed = null;
  try { parsed = new URL(value); } catch {}
  if (!parsed || parsed.protocol !== "http:" || parsed.hostname !== "127.0.0.1" || !parsed.port ||
      parsed.origin !== value.replace(/\/$/, "")) {
    refuse("stand_in_invalid", "The customer-mode stand-in must be an exact http://127.0.0.1:<port> origin.");
  }
  checkPort(Number(parsed.port), registry);
  return parsed.origin;
}

// Default: preview mode, unchanged. customer: {catalogFixture} opts into the ordinary customer
// model workspace with the loopback catalogue stand-in (profile must carry the customer QA prefix).
function startServer({python, profile, port, registry, customer = null}) {
  checkPort(port, registry);
  const customerArgs = [];
  if (customer) {
    const name = path.basename(profile);
    if (!registry.qaCustomerPrefix || !name.startsWith(registry.qaCustomerPrefix)) {
      refuse("profile_prefix", "Customer mode needs a " + registry.qaCustomerPrefix + "<run> profile.");
    }
    customerArgs.push("--customer-model-workspace", "--account-catalog-fixture", standInOrigin(customer.catalogFixture, registry));
  }
  if (port !== 0) return launchServer(python, profile, port, registry, customerArgs);

  let server = null;
  let cancelled = false;
  const started = freePort(registry).then(selected => {
    if (cancelled) refuse("launch_cancelled", "The QA server was stopped before launch.");
    server = launchServer(python, profile, selected, registry, customerArgs);
    return server;
  });
  // Keep the synchronous handle while the default port probe runs.
  return {
    get child() { return server ? server.child : null; },
    ready: started.then(server => server.ready),
    exited: started.then(server => server.exited, () => null),
    [cancelStart]() { cancelled = true; },
  };
}

function launchServer(python, profile, port, registry, customerArgs) {
  const args = ["-B", "-X", "utf8", SERVER_PATH, "--project", PROJECT, "--engine", ENGINE_PATH,
    "--node", process.execPath, "--profile", profile, "--port", String(port), "--foreground-token-plan", ...customerArgs];
  const child = spawn(python, args,
  {cwd: path.dirname(SERVER_PATH), stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
  const exited = new Promise(resolve => child.once("exit", code => resolve(code)));
  const ready = new Promise((resolve, reject) => {
    let out = "";
    let err = "";
    const timer = setTimeout(() => reject(new Error("The QA server did not report its address within 30 s.")), 30000);
    child.stderr.on("data", chunk => { err = (err + chunk).slice(-2000); });
    child.stdout.on("data", chunk => {
      out += chunk;
      const match = /^http:\/\/127\.0\.0\.1:(\d+)\s*$/m.exec(out);
      if (!match) return;
      clearTimeout(timer);
      const bound = Number(match[1]);
      try {
        checkPort(bound, registry);
        if (port && bound !== port) refuse("port_mismatch", "The QA server bound " + bound + " instead of " + port + ".");
        resolve(new URL("http://127.0.0.1:" + bound + "/"));
      } catch (error) { reject(error); }
    });
    child.once("error", error => { clearTimeout(timer); reject(error); });
    child.once("exit", code => { clearTimeout(timer); reject(new Error("The QA server exited (" + code + "): " + err.trim())); });
  });
  return {child, exited, ready};
}

function getJson(origin, pathname) {
  return new Promise((resolve, reject) => {
    const request = http.get(new URL(pathname, origin), {timeout: 10000}, res => {
      let body = "";
      res.setEncoding("utf8");
      res.on("data", chunk => { body += chunk; });
      res.on("end", () => {
        if (res.statusCode !== 200) return reject(new Error(pathname + " returned HTTP " + res.statusCode));
        try { resolve(JSON.parse(body)); } catch (error) { reject(error); }
      });
    });
    request.on("timeout", () => request.destroy(new Error(pathname + " timed out")));
    request.on("error", reject);
  });
}

async function stopServer(server) {
  if (!server) return true;
  const child = server.child;
  if (child === null) {
    server[cancelStart]();
    await server.exited;
    return true;
  }
  if (child.exitCode !== null || child.signalCode) return true;
  child.kill();
  const code = await Promise.race([server.exited, new Promise(resolve => setTimeout(() => resolve("timeout"), 10000))]);
  return code !== "timeout";
}

function removeProfile(profile) {
  if (!profile || !profile.owned) return false;
  fs.rmSync(profile.dir, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
  return !fs.existsSync(profile.dir);
}

module.exports = {
  IsolationRefused, REGISTRY_PATH, loadRegistry, checkPort, checkProfile, parseArgs, refuseUnsafe, qaPrefixFor,
  createProfile, freePort, requireServerInputs, startServer, stopServer, removeProfile, getJson,
};
