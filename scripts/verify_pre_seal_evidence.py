"""Offline custody, source pin and physical LF citation checks for evidence bundles."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

SEAL = "SHA256SUMS.txt"
TOKEN = re.compile(r"{{[^{}]*}}|<SHA256>|TBD_HASH|TODO_HASH|FIXME_PIN")
SPAN = r"L?(-?\d+)(?:\s*[-–]\s*L?(-?\d+))?"
CITE = re.compile(
    rf"(?:(\[)|`)(?P<ref>[\w.-]+)(?::\s*|\s+L)"
    rf"(?P<lines>{SPAN}(?:\s*,\s*{SPAN})*)(?(1)\]|`)"
)
DIVIDER = re.compile(r":?-{3,}:?")


def separator(line):
    cells = line.strip().strip("|").split("|")
    return "|" in line and all(DIVIDER.fullmatch(c.strip()) for c in cells)


def visible(text):
    """Retain physical positions while masking fenced examples."""
    fence = None
    for line in text.split("\n"):
        if fence:
            if fence.fullmatch(line):
                fence = None
        elif match := re.match(r"^ {0,3}(`{3,}(?!.*`)|~{3,})", line):
            mark = match[1]
            fence = re.compile(rf" {{0,3}}{mark[0]}{{{len(mark)},}}\s*")
        else:
            yield line
            continue
        yield ""


def verdict(name):
    return re.fullmatch(r"role[12](?:-[a-z0-9]+)*-verdict(?:-[a-z0-9]+)*\.md", name, re.I | re.ASCII)


def decode(name, raw, errors):
    for marker, label in [(b"\r", "CR"), (b"\0", "NUL"), (b"\xef\xbf\xbd", "U+FFFD")]:
        if marker in raw:
            errors.append(f"{name}: {label}")
    if raw.startswith(b"\xef\xbb\xbf"):
        errors.append(f"{name}: BOM")
    if not raw.endswith(b"\n"):
        errors.append(f"{name}: missing trailing LF")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        errors.append(f"{name}: invalid UTF-8")
        return ""


def inventory(directory, errors):
    # iterdir propagates read errors. Do not descend into linked directories.
    for path in sorted(directory.iterdir(), key=lambda p: p.name):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            errors.append(f"unexpected link: {path}")
        elif path.is_dir():
            yield from inventory(path, errors)
        elif path.is_file():
            yield path
        else:
            errors.append(f"unexpected entry: {path}")


def payloads(directory, allow, errors):
    if not directory.is_dir():
        raise ValueError(f"invalid bundle directory: {directory}")
    files = {}
    for path in inventory(directory, errors):
        name = path.relative_to(directory).as_posix()
        if verdict(path.name):
            if not allow:
                errors.append(f"detached verdict: {name}")
        else:
            files[name] = path
    if SEAL not in files:
        errors.append(f"missing {SEAL}")
        return
    seal = decode(SEAL, files.pop(SEAL).read_bytes(), errors)
    listed = {}
    for i, line in enumerate(seal.removesuffix("\n").split("\n"), 1):
        match = re.fullmatch(r"([a-fA-F0-9]{64}) [ *](.+)", line)
        if not match:
            errors.append(f"{SEAL}:{i}: malformed entry")
            continue
        digest, name = match.groups()
        if name == SEAL or verdict(Path(name).name):
            errors.append(f"forbidden seal entry: {name}")
        elif name in listed:
            errors.append(f"duplicate seal entry: {name}")
        elif name not in files:
            errors.append(f"missing or case-mismatched payload: {name}")
        else:
            listed[name] = digest.lower()
    if not listed:
        errors.append("no sealed payload")
    for name, path in files.items():
        raw = path.read_bytes()
        if name not in listed:
            errors.append(f"unsealed stray file: {name}")
        elif hashlib.sha256(raw).hexdigest() != listed[name]:
            errors.append(f"{name}: seal digest mismatch")
        yield name, decode(name, raw, errors)


def cells(line):
    return [x.strip().strip("`*") for x in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def registers(name, lines, errors):
    for i, line in enumerate(lines[:-1]):
        if "|" not in line or not separator(lines[i + 1]):
            continue
        headers = [h.lower() for h in cells(line)]
        if "ref" not in headers:
            continue
        columns = {}
        duplicates = set()
        for j, h in enumerate(headers):
            for key, pattern in (("ref", r"^ref$"),
                                 ("path", r"\bpath\b|^(?:source )?file(?:name)?$"),
                                 ("bytes", r"\bbytes?\b"), ("lf", r"\blf\b"),
                                 ("sha256", r"sha[- ]?256")):
                if re.search(pattern, h):
                    if key in columns:
                        duplicates.add(key)
                    else:
                        columns[key] = j
                    break
        if "path" not in columns:
            continue
        if duplicates:
            for key in sorted(duplicates):
                errors.append(f"{name}:{i + 1}: duplicate column: {key}")
            continue
        for j in range(i + 2, len(lines)):
            row = lines[j]
            if "|" not in row or (line.lstrip().startswith("|") and not row.lstrip().startswith("|")):
                break
            values = cells(row)
            if len(values) <= max(columns.values()):
                raise ValueError(f"incomplete register row after line {i + 1}")
            pin = {k: values[j] for k, j in columns.items()}
            ref = pin.pop("ref")
            for key in ("bytes", "lf", "sha256"):
                if pin.get(key) in ("", "-", "—"):
                    del pin[key]
                elif key in pin and key != "sha256":
                    pin[key] = int(pin[key])
            yield ref, pin


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate Ref or field: {key}")
        result[key] = value
    return result


def source(root, ref, pin, errors):
    if not ref or not isinstance(pin, dict) or not isinstance(pin.get("path"), str) or not pin["path"]:
        raise ValueError(f"{ref}: expected source path")
    unknown = pin.keys() - {"path", "bytes", "lf", "sha256"}
    if unknown:
        raise ValueError(f"{ref}: unknown pin fields {sorted(unknown)}")
    path = Path(pin["path"])
    if not path.is_absolute():
        path = (root / path).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"{ref}: source outside repo root")
    if not path.is_file():
        errors.append(f"{ref}: missing source {path}")
        return []
    raw = path.read_bytes()
    for key, actual in (("bytes", len(raw)), ("lf", raw.count(b"\n"))):
        if key in pin and (type(pin[key]) is not int or pin[key] != actual):
            errors.append(f"{ref}: {key} mismatch, observed {actual}")
    if "sha256" in pin:
        digest = pin["sha256"]
        if (not isinstance(digest, str) or not re.fullmatch("[0-9a-fA-F]{8,64}", digest)
                or not hashlib.sha256(raw).hexdigest().startswith(digest.lower())):
            errors.append(f"{ref}: SHA-256 mismatch")
    lines = raw.decode("utf-8").split("\n")
    if not lines[-1]:
        lines.pop()
    return lines


def defect(lines, start, end, strict):
    if min(start, end) < 1 or max(start, end) > len(lines):
        return f"out of bounds (1..{len(lines)})"
    if start > end:
        return "inverted range"
    for n in (start, end):
        if not lines[n - 1].strip():
            return f"blank endpoint {n}"
        if separator(lines[n - 1]):
            return f"separator endpoint {n}"
    if strict and start == end and re.match(r"^ {0,3}#{1,6}(?:[ \t]|$)", lines[start - 1]):
        return "heading-only citation"


def verify(args, errors, quotes):
    root = args.repo_root.resolve()
    if not root.is_dir():
        raise ValueError(f"invalid repo root: {root}")
    pins = {}
    if args.pins:
        pins = json.loads(args.pins.read_text(encoding="utf-8"), object_pairs_hook=unique)
        if not isinstance(pins, dict):
            raise ValueError("expected JSON object of source pins")
    docs = {}
    for name, text in payloads(args.bundle_dir, args.allow_verdicts, errors):
        lines = list(visible(text))
        for n, line in enumerate(lines, 1):
            if match := TOKEN.search(line):
                errors.append(f"{name}:{n}: unresolved placeholder {match[0]}")
        if name.lower().endswith(".md"):
            docs[name] = lines
            for ref, pin in registers(name, lines, errors):
                if ref in pins:
                    errors.append(f"duplicate Ref: {ref}")
                elif not ref:
                    errors.append("empty Ref")
                else:
                    pins[ref] = pin
    sources = {ref: source(root, ref, pin, errors) for ref, pin in pins.items()}
    for name, lines in docs.items():
        for n, line in enumerate(lines, 1):
            for match in CITE.finditer(line):
                ref = match["ref"]
                if ref not in sources:
                    errors.append(f"{name}:{n}: unknown Ref: {ref}")
                    continue
                src = sources[ref]
                for first, last in re.findall(SPAN, match["lines"]):
                    start, end = int(first), int(last or first)
                    issue = defect(src, start, end, not args.no_strict_endpoints)
                    if issue:
                        errors.append(f"{name}:{n}: {ref}:{start}-{end}: {issue}")
                    else:
                        quotes.append(dict(payload=name, line=n, ref=ref, start=start, end=end,
                                           start_text=src[start - 1], end_text=src[end - 1]))
    return len(sources)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle-dir", required=True, type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--pins", type=Path, help="JSON file mapping Ref to path and optional sha256, bytes, lf")
    parser.add_argument("--allow-verdicts", action="store_true", help="permit detached verdicts outside the seal")
    parser.add_argument("--no-strict-endpoints", action="store_true", help="allow single-line headings")
    parser.add_argument("--emit-quotes", action="store_true", help="print verified endpoints as JSON lines")
    parser.add_argument("--json-out", type=Path, help="new report file outside the bundle")
    args = parser.parse_args(argv)
    errors, quotes = [], []
    try:
        count = verify(args, errors, quotes)
        if args.json_out:
            if args.json_out.resolve().is_relative_to(args.bundle_dir.resolve()):
                raise ValueError("report must be outside bundle")
            with args.json_out.open("x", encoding="utf-8", newline="\n") as report:
                json.dump(dict(ok=not errors, errors=errors, sources=count, quotes=quotes), report)
                report.write("\n")
    except (OSError, ValueError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return 2
    for error in errors:
        print(error, file=sys.stderr)
    if args.emit_quotes:
        for quote in quotes:
            print(json.dumps(quote))
    print(f"{'FAIL' if errors else 'PASS'}: {count} sources, {len(quotes)} valid spans, {len(errors)} errors")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
