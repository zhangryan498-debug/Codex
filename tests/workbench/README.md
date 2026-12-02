# 工作台回归

`verify-workbench.cjs` 供预览线使用。脚本自己用新的 `bava-tokenplan-new-test-design-qa-<run>` profile 和空闲端口启动一次性工作台，结束时关闭服务并删除该 profile；它不再接受外部地址参数，也不要再传 `http://127.0.0.1:8788` 之类的 URL。该脚本会创建合成商品任务和测试账户，只能对本次新建的空白 profile 运行。浏览器只允许本机工作台来源。

## 参数

- `--port <端口>`：固定本次工作台端口；默认自动挑一个不在保留清单里的空闲端口。
- `--profile <目录>`：固定本次使用的 profile 目录；默认在系统临时目录新建 `bava-tokenplan-new-test-design-qa-<run>-` 开头的目录。该目录必须不存在，且名字符合这个前缀。
- `--plan-only`：只做隔离检查——分配 profile 和端口、打印 `QA-ISOLATION {json}`、删除 profile，不启动服务，也不用 Playwright。
- `--isolation-only`：启动一次性服务并核对 profile 与来源隔离，不跑完整的浏览器回归。

## 退出码与保留清单

- 退出码 `2`：在写入任何文件之前就被拒绝，标准错误打印 `REFUSED <code>: ...`。常见 code：`port_reserved`（端口在保留清单里）、`launcher_profile`（启动器或客户 profile）、`profile_prefix`（名字不符合 QA 前缀）、`profile_reused`（profile 已存在）、`external_target`（还传了旧的外部 URL）、`runtime_missing`（缺少项目自带 Python 或服务文件）。
- 保留端口和保留 profile 前缀只维护在 `tools/dt-client-poster-mvp/workbench-defaults.json`（O4 将以同一路径作为唯一注册表），脚本直接读这个文件；要改保留范围只改它，不要改脚本里的常量。

## 自检

`node tests/workbench/verify-qa-isolation.cjs` 用 Node 内置模块逐条检查上面的拒绝行为：每个用例打印一行 `PASS` 或 `FAIL`，全部通过时退出码为 0，任一条失败时退出码非 0。它不启动浏览器，也不需要 Playwright。

## 客户旅程（A1）

`node tests/workbench/verify-customer-journey.cjs` 只用 Node 内置模块和项目 Python，不用 Playwright、pngjs。它默认以普通客户模式启动一次性服务（`--customer-model-workspace` 加 `--account-catalog-fixture`，指向本机替身模型 `tests/workbench/customer-stand-in.cjs`），一次性 profile 用注册表里的 `qa_customer_profile_prefix`（`bava-tokenplan-new-test-customer-qa-`），并断言会话的 `model_workspace_customer` 与 `ordinary_visual_chain` 均为 `true`。同一套隔离检查照旧生效（保留端口与客户 profile 一律拒绝，退出码 `2`）。流程：接入替身模型 → 保存商品任务 → 经 `POST /api/tasks/{id}/ordinary-visual-chain`（Origin 与 Host 一致）生成 → 确认 → 出件 → 下载 → 冷重开（结束并重启同一 profile 的一次性服务）。核对下载的任务 ID 与版本、冷重开前后 PNG/PSD/源文件包哈希一致，并逐条检查五类请求被拒（旧 Token Plan 入口 `/token-plan-foreground`、未确认、错误任务、错误版本、替身不调用工具时生产保持阻断），打印 HTTP 状态和错误码。`--force-preview-boot` 是反向检查：以预览模式启动，必须在客户模式断言处失败（退出码非 0）。`verification.json` 里的 `client_requests_outside_origin` 只统计本脚本发出、且不指向本次一次性来源的请求；服务端自身的对外流量不在本脚本的测量范围内。支持 `--port`、`--profile`、`--plan-only`。PSD 引擎需要 `@napi-rs/canvas`、`sharp`、`ag-psd` 三个固定版本（见 `tools/psd-engine/package.json`）；`DT_PSD_DEPENDENCIES` 用分号列出本机已有的全部 `node_modules` 目录，必须同时覆盖这三个包，只给含 `ag-psd` 的目录会导致导出失败。`DT_POSTER_PYTHON` 指向项目 Python。完整预览回归 `verify-workbench.cjs` 同样需要这两个变量。

## 客户模式界面（F1/F2/F3）

`node tests/workbench/verify-customer-mode-surfaces.cjs` 只用 Node 内置模块和项目 Python，不接受参数。它经同一套隔离检查先后启动两个一次性服务：客户模式（`qa_customer_profile_prefix` 一次性 profile，加本机替身目录）和预览模式（`qa_profile_prefix`）。客户模式断言：页面没有 `data-fixture` 样例按钮、会话 `fixtures` 为空；页面与脚本不含「独立预览」「这份预览」；`POST /api/tasks`（CN、PH）和 `POST /api/tasks/poster` 带 `fixture` 时返回 HTTP 403 `samples_unavailable_in_customer_workspace`，且 profile 前后逐个文件的路径、大小、修改时间和 SHA-256 一致。预览模式断言：两个样例按钮和预览文字仍在，样例任务返回 202。两种模式下 `GET /favicon.ico` 均为 204。结束时停止服务并删除两个 profile。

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
