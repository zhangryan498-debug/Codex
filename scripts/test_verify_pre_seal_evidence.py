"""Offline CLI checks using disposable evidence and source files."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("verify_pre_seal_evidence.py").resolve()


def digest(data):
    return hashlib.sha256(data).hexdigest()


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bundle = self.root / "bundle"
        self.bundle.mkdir()
        self.note = self.bundle / "note.md"
        self.seal = self.bundle / "SHA256SUMS.txt"
        self.source = self.root / "source.md"
        raw = "# Header\n  α  \n \t\n|---|---|\nvalue\n| :---: | ---: |\n7\n8\nlast\n".encode()
        self.source.write_bytes(raw)
        self.pin = dict(path=self.source.name, bytes=len(raw), lf=9, sha256=digest(raw))
        self.row = f"| `R` | `source.md` | {len(raw)} | 9 | `{digest(raw)[:8].upper()}` |\n"
        self.register = "| Ref | Repo-relative path | Bytes | LF | SHA-256 |\n|---|---|---|---|---|\n" + self.row
        self.pins = self.root / "pins.json"
        self.write(self.register + "\n[R:2]\n")

    def write(self, text):
        raw = text.encode() if isinstance(text, str) else text
        self.note.write_bytes(raw)
        self.seal.write_bytes(f"{digest(raw)}  note.md\n".encode())

    def check(self, code, diagnostic, *flags):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--bundle-dir", str(self.bundle),
             "--repo-root", str(self.root), *map(str, flags)],
            capture_output=True, text=True, cwd=self.root, encoding="utf-8")
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        self.assertIn(diagnostic, result.stderr if code else result.stdout)
        return result.stdout

    def test_register_quotes(self):
        self.write(self.register + "\n[R:2] [R:2-9] [R:L2-L9] [R L2-9] [R L2–9] "
                   "`R:2` `R:2-9` `R:L2-L9` [R:2,9]\n")
        report = self.root / "result.json"
        output = self.check(0, "10 valid spans", "--emit-quotes", "--json-out", report)
        quotes = json.loads(report.read_bytes())["quotes"]
        self.assertEqual([json.loads(s) for s in output.splitlines()[:-1]], quotes)
        self.assertEqual(len(quotes), 10)
        self.assertEqual((quotes[1]["start"], quotes[1]["start_text"]), (2, "  α  "))
        self.assertEqual((quotes[1]["end"], quotes[1]["end_text"]), (9, "last"))

    def test_manifest(self):
        self.write("[R:L2-9]\n")
        self.pins.write_text(json.dumps({"R": dict(self.pin, path=str(self.source))}))
        self.seal.write_bytes(self.seal.read_bytes().replace(b"  ", b" *"))
        self.check(0, "1 valid spans", "--pins", self.pins)

    def test_physical_lf(self):
        self.source.write_bytes(b"one\x0btwo\nlast")
        self.write("|Ref|Path|\n|---|---|\n|R|source.md|\n\n[R:2]\n")
        self.check(0, '"start_text": "last"', "--emit-quotes")

    def test_unknown_ref(self):
        self.check(0, "1 valid spans")
        self.write(self.register + "\n[R:2] [X:999]\n")
        self.check(1, "note.md:5: unknown Ref: X")

    def test_bad_spans(self):
        for span, reason in [("L5-11", "out of bounds"), ("0", "out of bounds"), ("-1", "out of bounds"),
                             ("10", "out of bounds"), ("L8-4", "inverted"),
                             ("3-5", "blank endpoint"), ("2-3", "blank endpoint"),
                             ("4-8", "separator"), ("2-6", "separator"), ("2,3", "blank")]:
            with self.subTest(span=span):
                self.write(self.register + f"\n[R:{span}]\n")
                self.check(1, reason)

    def test_heading(self):
        self.write(self.register + "\n[R:1]\n")
        self.check(1, "heading-only")
        self.check(0, "1 valid spans", "--no-strict-endpoints")

    def test_indented_heading(self):
        raw = b"  #" + self.source.read_bytes()
        self.source.write_bytes(raw)
        pin = dict(self.pin, bytes=len(raw), sha256=digest(raw))
        self.pins.write_text(json.dumps({"R": pin}))
        self.write("[R:1]\n")
        self.check(1, "heading-only", "--pins", self.pins)
        self.check(0, "1 valid spans", "--pins", self.pins, "--no-strict-endpoints")

    def test_pin_defects(self):
        self.write("[R:2]\n")
        for key, value, reason in [("sha256", "0" * 64, "SHA-256 mismatch"),
                                   ("sha256", self.pin["sha256"][:7], "SHA-256 mismatch"),
                                   ("lf", 8, "lf mismatch"), ("bytes", 1, "bytes mismatch"),
                                   ("path", "missing", "missing source")]:
            with self.subTest(key=key):
                self.pins.write_text(json.dumps({"R": {**self.pin, key: value}}))
                self.check(1, reason, "--pins", self.pins)

    def test_duplicate_register_column(self):
        self.check(0, "1 valid spans")
        for second in ("SHA-256", "sha256", "SHA 256"):
            with self.subTest(second=second):
                self.write(f"| Ref | Path | SHA-256 | {second} |\n|---|---|---|---|\n"
                           f"| R | source.md | {'0' * 64} | {self.pin['sha256']} |\n\n[R:2]\n")
                self.check(1, "note.md:1: duplicate column: sha256")

    def test_duplicate_ref(self):
        self.write(self.register + self.row)
        self.check(1, "duplicate Ref")
        self.pins.write_text('{"R": {}, "R": {}}')
        self.check(2, "duplicate Ref", "--pins", self.pins)

    def test_bytes(self):
        for bad, reason in [(b"\xef\xbb\xbf", "BOM"), (b"\r", "CR"), (b"\0", "NUL"),
                            (b"\xff", "invalid UTF-8"), ("\ufffd".encode(), "U+FFFD"),
                            (b"", "missing trailing LF")]:
            with self.subTest(reason=reason):
                self.write(bad + b"\n" if bad else b"x")
                self.check(1, reason)
                self.write("ok\n")
                seal = self.seal.read_bytes()
                self.seal.write_bytes(bad + seal if reason == "BOM" else seal[:-1] + bad + (b"\n" if bad else b""))
                self.check(1, reason)

    def test_stray_and_verdict(self):
        extra = self.bundle / "extra.txt"
        extra.write_bytes(b"extra\n")
        self.check(1, "unsealed stray")
        extra.rename(self.bundle / "Role1-Verdict.md")
        self.check(1, "detached verdict")
        self.check(0, "PASS", "--allow-verdicts")
        self.seal.write_bytes(self.seal.read_bytes() + digest(b"extra\n").encode() + b"  Role1-Verdict.md\n")
        self.check(1, "forbidden seal entry", "--allow-verdicts")

    def test_verdict_summary_is_payload(self):
        summary = self.bundle / "verdict-summary.md"
        raw = b"summary\n"
        summary.write_bytes(raw)
        self.check(1, "unsealed stray file: verdict-summary.md", "--allow-verdicts")
        self.seal.write_bytes(self.seal.read_bytes() + f"{digest(raw)}  {summary.name}\n".encode())
        self.check(0, "PASS", "--allow-verdicts")

    def test_bad_seal(self):
        seal = self.seal.read_bytes()
        for modified, reason in [(seal * 2, "duplicate seal"), (b"junk\n", "malformed"),
                                 (seal.replace(b"note", b"Note"), "case-mismatched"),
                                 (b"0" * 64 + seal[64:], "seal digest mismatch"),
                                 (seal.replace(b"note.md", b"SHA256SUMS.txt"), "forbidden seal entry"),
                                 (seal.replace(b"note.md", b"../source.md"), "missing")]:
            with self.subTest(reason=reason):
                self.seal.write_bytes(modified)
                self.check(1, reason)
        self.seal.unlink()
        self.check(1, "missing SHA256SUMS.txt")

    def test_fences(self):
        for token in ("{{value}}", "<SHA256>", "TBD_HASH", "TODO_HASH", "FIXME_PIN"):
            with self.subTest(token=token):
                self.write(token + "\n")
                self.check(1, "unresolved placeholder")
        self.write(self.register + "\n````md\n```\n[R:100] {{x}}\n````\n~~~\nTODO_HASH\n~~~\n")
        self.check(0, "0 valid spans")

    def test_inline_backticks(self):
        self.write("~~~example\nTODO_HASH\n~~~\n")
        self.check(0, "PASS")
        self.write("```example```\nTODO_HASH\n")
        self.check(1, "note.md:2: unresolved placeholder TODO_HASH")

    def test_nested_payload(self):
        sub = self.bundle / "sub"
        sub.mkdir()
        raw = b"more evidence\n"
        (sub / "text.txt").write_bytes(raw)
        self.check(1, "unsealed stray file: sub/text.txt")
        self.seal.write_bytes(self.seal.read_bytes() + f"{digest(raw)}  sub/text.txt\n".encode())
        self.check(0, "PASS")

    def test_input_errors(self):
        self.check(2, "input error", "--pins", self.pins)
        self.check(2, "outside bundle", "--json-out", self.note)
        self.check(0, "PASS")


if __name__ == "__main__":
    unittest.main()
