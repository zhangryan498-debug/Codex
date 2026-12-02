# 工作台回归

`verify-workbench.cjs` 供预览线使用。先用新的 `bava-tokenplan-new-test-design-` profile 和可用端口启动工作台，再显式传入该回环地址，例如 `node tests/workbench/verify-workbench.cjs http://127.0.0.1:8784`。该脚本会创建合成商品任务和测试账户，应使用空白测试 profile。浏览器只允许本机工作台来源。

`DT_QA_NODE_MODULES` 可以指向已有 Playwright、pngjs 目录，`DT_QA_CHROME` 指向本机 Chrome。没有这些依赖时先查看本机运行指引。合成回执和文件放在系统临时目录，脚本打印实际位置。真人验收、网络和模型供应商不在该回归范围。

## Run the workbench suites

Run from the repository root in PowerShell. Use the project virtual environment when it is present or an existing local Python, such as the bundled Codex runtime.

```powershell
$workbenchPython = if (Test-Path -LiteralPath '.venv\Scripts\python.exe' -PathType Leaf) {
    '.\.venv\Scripts\python.exe'
} else {
    Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
}
& $workbenchPython -I -B -X utf8 tests/workbench/run_workbench_tests.py
```

The runner probes the project virtual environment, the selected Python, Node, `faster_whisper`, Pillow, Playwright, pngjs, and Chrome. It uses the selected Python for the suites and the isolated preview server. `faster_whisper` is reported for local speech readiness. The table lists the covered workbench checks.

| Suite | Timeout | Prerequisites |
| --- | ---: | --- |
| Demo customer model, provider wire, and CN draft resume | 30 s each | Existing Python |
| QA isolation self-test | 300 s | Node, the F4 isolation files, and a system TCP range that excludes the registry's reserved ports |
| Preview isolation | 60 s | Node, the F4 isolation files, and Pillow |
| Browser regression | 240 s | Preview prerequisites, Playwright, pngjs, and Chrome |

The browser regression is optional. Add `--browser` for a run that includes the existing browser dependencies. The runner uses the workbench verifier's existing `DT_QA_NODE_MODULES` and `DT_QA_CHROME` settings. It uses already installed dependencies.

The preview uses a fresh temporary profile through F4 and an explicit unreserved loopback port. F4 uses `tools/dt-client-poster-mvp/workbench-defaults.json` to guard the launcher profiles and reserved ports. On a checkout without F4, the Python suites run and the F4 suites report why they are skipped. The provider wire suite uses an isolated loopback fixture with an explicit unreserved port. The F4 self-test uses OS-assigned ports in its plan checks, so the runner skips it when the OS can select a reserved port or the range cannot be verified.

Each suite reports its exit code, timeout, or skip reason. The final `SUMMARY` gives pass, fail, and skip totals, including the F4 registry and temp check when F4 is available. Exit code `1` means at least one failure or timeout. Exit code `0` means every suite that ran passed.
