"""Test-only guard for verify-ph-report-fixture.cjs. Loaded through PYTHONPATH as sitecustomize.

Never imported by product code. Active only when PHFX_GUARD=1, so a stray PYTHONPATH does nothing.

1. Network seal: an audit hook refuses every socket connect, name lookup, send or bind whose host is not
   loopback, raising PermissionError and printing "PHFX-NET deny ..." to stderr.
2. Write seal (evidence only): every file or folder write outside PHFX_PROFILE is printed as
   "PHFX-WRITE-OUTSIDE <path>" so the fixture can fail on it.
3. Line evidence: sys.monitoring reports the first execution of each target line as
   "PHFX-LINE <file>:<line>" (targets come from PHFX_LINES, "file:line,file:line").
"""
import os
import sys

if os.environ.get("PHFX_GUARD") == "1":
    _LOOPBACK = {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
    _err = sys.__stderr__

    def _say(text):
        try:
            _err.write(text + "\n")
            _err.flush()
        except Exception:
            pass

    def _host_allowed(host):
        if isinstance(host, bytes):
            host = host.decode("ascii", "replace")
        if host is None or host == "":
            return True  # getaddrinfo(None, port) is a local wildcard lookup, not a remote name
        return str(host).strip("[]").lower() in _LOOPBACK

    _profile = os.environ.get("PHFX_PROFILE")
    # The temp folder can be spelled two ways on Windows (8.3 short name or long name), so both spellings count.
    _roots = {os.path.normcase(os.path.abspath(_profile)), os.path.normcase(os.path.realpath(_profile))} if _profile else None
    _WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

    def _inside(full):
        return any(full == root or full.startswith(root + os.sep) for root in _roots)

    def _outside(path):
        if _roots is None or isinstance(path, int):
            return None
        try:
            full = os.path.normcase(os.path.abspath(os.fsdecode(path)))
        except Exception:
            return repr(path)
        if _inside(full):
            return None
        try:
            if _inside(os.path.normcase(os.path.realpath(full))):
                return None
        except Exception:
            pass
        # The NUL device is not state.
        if os.path.basename(full) in ("nul", "/dev/null"):
            return None
        return full

    def _deny(what):
        _say("PHFX-NET deny " + what)
        raise PermissionError("PHFX sealed fixture: network access refused (" + what + ")")

    def _hook(event, args):
        if event.startswith("socket."):
            if event in ("socket.connect", "socket.sendto", "socket.bind"):
                address = args[1]
                if isinstance(address, tuple) and address and not _host_allowed(address[0]):
                    _deny(event + " " + repr(address[:2]))
            elif event == "socket.getaddrinfo":
                if not _host_allowed(args[0]):
                    _deny(event + " " + repr(args[0]))
            elif event in ("socket.gethostbyname", "socket.gethostbyaddr", "socket.gethostbyname_ex",
                           "socket.getnameinfo"):
                host = args[0][0] if event == "socket.getnameinfo" and isinstance(args[0], tuple) else args[0]
                if not _host_allowed(host):
                    _deny(event + " " + repr(host))
            return
        if event == "open":
            path, mode, flags = args
            writes = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                     (mode is None and isinstance(flags, int) and flags & _WRITE_FLAGS)
            if writes:
                where = _outside(path)
                if where:
                    _say("PHFX-WRITE-OUTSIDE open " + where)
            return
        if event in ("os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.replace", "os.truncate",
                     "shutil.copyfile", "shutil.rmtree", "shutil.move"):
            targets = args[1:2] if event in ("os.rename", "os.replace", "shutil.copyfile", "shutil.move") else args[:1]
            for path in targets:
                where = _outside(path)
                if where:
                    _say("PHFX-WRITE-OUTSIDE " + event + " " + where)
            return
        if event == "subprocess.Popen":
            _say("PHFX-SPAWN " + repr(args[0]) + " " + repr(args[1])[:200])

    sys.addaudithook(_hook)
    _say("PHFX-NET active pid=" + str(os.getpid()))

    _targets = {}
    _tool_dir = os.environ.get("PHFX_TOOL_DIR")
    for item in filter(None, os.environ.get("PHFX_LINES", "").split(",")):
        name, line = item.rsplit(":", 1)
        full = os.path.normcase(os.path.abspath(os.path.join(_tool_dir or "", name)))
        _targets.setdefault(full, set()).add(int(line))

    if _targets and hasattr(sys, "monitoring"):
        _mon = sys.monitoring
        _TOOL = _mon.COVERAGE_ID
        _files = {}

        def _line(code, number):
            key = code.co_filename
            full = _files.get(key)
            if full is None:
                full = _files[key] = os.path.normcase(os.path.abspath(key))
            wanted = _targets.get(full)
            if wanted and number in wanted:
                _say("PHFX-LINE " + os.path.basename(full) + ":" + str(number) + " pid=" + str(os.getpid()))
            return _mon.DISABLE

        _mon.use_tool_id(_TOOL, "phfx-line-evidence")
        _mon.register_callback(_TOOL, _mon.events.LINE, _line)
        _mon.set_events(_TOOL, _mon.events.LINE)
        _say("PHFX-TRACE active targets=" + str(sum(len(v) for v in _targets.values())))
