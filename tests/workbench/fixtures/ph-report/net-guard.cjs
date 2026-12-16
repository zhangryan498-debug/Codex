"use strict";

// Test-only network seal for verify-ph-report-fixture.cjs. Required by the fixture itself and passed to every
// child Node process through NODE_OPTIONS=--require. Any TCP connect or name lookup to a host other than loopback
// throws before a packet leaves, and prints "PHFX-NET deny node <host>" to stderr. Pipes and IPC are untouched.

const dns = require("node:dns");
const net = require("node:net");

const LOOPBACK = new Set(["127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"]);
const allowed = host => host === undefined || host === null || host === "" ||
  LOOPBACK.has(String(host).replace(/^\[|\]$/g, "").toLowerCase());

function deny(what) {
  try { process.stderr.write("PHFX-NET deny node " + what + "\n"); } catch {}
  const error = new Error("PHFX sealed fixture: network access refused (" + what + ")");
  error.code = "PHFX_NET_DENIED";
  throw error;
}

// net.Socket#connect(options[, cb]) | (port[, host][, cb]) | (path[, cb]) | (normalizedArgsArray)
function targetHost(args) {
  let first = args[0];
  if (Array.isArray(first)) first = first[0];
  if (first && typeof first === "object") return first.path !== undefined ? null : (first.host ?? "localhost");
  if (typeof first === "number" || (typeof first === "string" && /^\d+$/.test(first))) {
    return typeof args[1] === "string" ? args[1] : "localhost";
  }
  return null; // a pipe path
}

if (!net.Socket.prototype.connect.phfxGuard) {
  const connect = net.Socket.prototype.connect;
  const guarded = function (...args) {
    const host = targetHost(args);
    if (host !== null && !allowed(host)) deny("connect " + host);
    return connect.apply(this, args);
  };
  guarded.phfxGuard = true;
  net.Socket.prototype.connect = guarded;

  const lookup = dns.lookup;
  dns.lookup = function (host, ...rest) {
    if (!allowed(host)) deny("lookup " + host);
    return lookup.call(this, host, ...rest);
  };
  const promised = dns.promises.lookup;
  dns.promises.lookup = function (host, ...rest) {
    if (!allowed(host)) deny("lookup " + host);
    return promised.call(this, host, ...rest);
  };
  for (const name of ["resolve", "resolve4", "resolve6", "resolveAny", "reverse"]) {
    if (typeof dns[name] === "function") dns[name] = host => deny(name + " " + host);
    if (typeof dns.promises[name] === "function") dns.promises[name] = async host => deny(name + " " + host);
  }
}

try { process.stderr.write("PHFX-NET node active pid=" + process.pid + "\n"); } catch {}

module.exports = {active: true, allowed};
