"""Check the Windows launcher with a synthetic engine and a server that only records arguments."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


APP = Path(__file__).resolve().parents[2] / "tools" / "dt-client-poster-mvp"


@unittest.skipUnless(os.name == "nt", "Requires Windows cmd.exe.")
class WindowsLauncherTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix="dt-launcher-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.launcher_dir = self.root / "tools" / APP.name
        self.launcher_dir.mkdir(parents=True)
        for name in ("Start-DT-Poster.cmd", "launch.py"):
            shutil.copyfile(APP / name, self.launcher_dir / name)
        (self.launcher_dir / "profile_paths.py").write_text("class ProfilePathError(ValueError): pass\n")
        (self.launcher_dir / "server.py").write_text(
            "import json, sys\ndef main():\n    print(json.dumps(sys.argv[1:]))\n"
        )
        engine = self.root / "tools" / "psd-engine" / "engine.cjs"
        engine.parent.mkdir()
        engine.write_text("exports.render = () => ({ psd: { status: 'EXPORTED_AND_READ_BACK' } });\n")

        node = shutil.which("node.exe")
        self.assertIsNotNone(node, "Put the existing project Node.js on PATH to run this check.")
        self.node = Path(node).resolve()
        if " " not in str(self.node):
            node_dir = self.root / "Node with spaces"
            node_dir.mkdir()
            self.node = Path(shutil.copyfile(self.node, node_dir / "node.exe"))

        self.system32 = Path(os.environ["SystemRoot"]) / "System32"
        self.local = self.root / "Local App Data"

    def run_launcher(self, *args, path_node=True, explicit_node=None):
        path = [str(self.system32)]
        if path_node:
            path.insert(0, str(self.node.parent))
        env = {
            "SystemRoot": os.environ["SystemRoot"],
            "LOCALAPPDATA": str(self.local),
            "TEMP": str(self.root),
            "TMP": str(self.root),
            "PATH": os.pathsep.join(path),
            "PATHEXT": ".COM;.EXE;.BAT;.CMD",
            "DT_POSTER_PYTHON": sys.executable,
        }
        if explicit_node is not None:
            env["DT_POSTER_NODE"] = explicit_node
        launcher = self.launcher_dir.relative_to(self.root) / "Start-DT-Poster.cmd"
        return subprocess.run(
            [str(self.system32 / "cmd.exe"), "/d", "/c", str(launcher), *args],
            cwd=self.root, env=env, stdin=subprocess.DEVNULL,
            capture_output=True, encoding="utf-8", timeout=30,
        )

    def assert_launch(self, result, profile, port, *, customer, browser):
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        args = json.loads(result.stdout)
        self.assertEqual(Path(args[args.index("--node") + 1]), self.node)
        self.assertEqual(Path(args[args.index("--profile") + 1]), profile)
        self.assertEqual(args[args.index("--port") + 1], str(port))
        self.assertIn("--foreground-token-plan", args)
        self.assertEqual("--customer-model-workspace" in args, customer)
        self.assertEqual("--open-browser" in args, browser)
        self.assertFalse(profile.exists())

    def test_path_only_selects_customer_defaults(self):
        profile = self.local / "DT" / "IndependentWorkbench" / "bava-tokenplan-new-customer-redesign"
        self.assert_launch(self.run_launcher(), profile, 8788, customer=True, browser=True)

    def test_explicit_preview_with_spaced_node_path(self):
        profile = self.local / "DT" / "IndependentWorkbench" / "bava-tokenplan-new-test-design-workspace"
        for explicit_node in (str(self.node), f'"{self.node}"'):
            with self.subTest(quoted=explicit_node.startswith('"')):
                result = self.run_launcher("--preview", "", "", "--no-browser",
                                           path_node=False, explicit_node=explicit_node)
                self.assert_launch(result, profile, 8735, customer=False, browser=False)

    def test_customer_profile_and_port_overrides(self):
        profile = self.root / "Selected profile & data" / "bava-tokenplan-new-customer-stand-in"
        result = self.run_launcher(str(profile), "0", "--no-browser")
        self.assert_launch(result, profile, 0, customer=True, browser=False)

    def test_legacy_preview_selector(self):
        profile = self.root / "Selected profile & data" / "bava-tokenplan-new-test-design-stand-in"
        result = self.run_launcher(str(profile), "0", "--no-browser", "--foreground-token-plan")
        self.assert_launch(result, profile, 0, customer=False, browser=False)

    def test_missing_node_reports_preflight_error(self):
        for path_node, explicit_node in ((False, None), (True, str(self.root / "missing node.exe"))):
            with self.subTest(path_node=path_node):
                result = self.run_launcher("", "", "--no-browser",
                                           path_node=path_node, explicit_node=explicit_node)
                self.assertEqual(result.returncode, 1)
                self.assertIn("[node]", result.stderr)


if __name__ == "__main__":
    unittest.main()
