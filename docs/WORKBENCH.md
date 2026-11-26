# 运行工作台

工作台入口文件为 `tools/dt-client-poster-mvp/launch.py`。Windows 启动器 `Start-DT-Poster.cmd` 也随代码保留。两条开发线共用本地 PSD 引擎。启动时实际做一次合成导出、PSD 回读；缺依赖时启动失败。整个流程使用本机文件。

## 先定位本机依赖

- Windows Python 3.10 或更新，项目岗位配置生成器使用 Python 3.11+ 的 `tomllib`。商品启动经现成 Python 3.12 和 Pillow 13.0.0 验证。可使用指定的本机解释器，个人配置和 .venv 不在 Git。
- Node.js 和三个已有模块 `@napi-rs/canvas 0.1.100`、`sharp 0.35.5`、`ag-psd 34.2.1`。优先解析 `tools/psd-engine/node_modules`；模块已装在别处时，设置 `DT_PSD_DEPENDENCIES` 为本机模块目录列表，Windows 用分号分隔。引擎清单在 `tools/psd-engine/package.json`。无需复制缓存或在启动时下载。
- 浏览器回归可使用本机 Playwright 1.62.1、pngjs 7.0.0 和 Chrome。旧项目中的转写模型、GPU 库、FFmpeg／OpenMontage 及 WinRT OCR 二进制均保持原位置。具体岗位运行前复核 `interface/` 的依赖和本机资料授权。本次商品启动和浏览器检查没有验证这些岗位依赖。

## 默认开发线 · 本机预览

在仓库根目录 PowerShell 运行。变量由本机填写，路径和端口须使用新建测试目录，不指向正在使用的任务。

```powershell
$dtPython = '<现有 Python 的完整路径>'
$dtNode = (Get-Command node).Source
$env:DT_PSD_DEPENDENCIES = '<本机模块目录>;<本机 ag-psd 模块目录>'
$dtProject = (Get-Location).Path
$dtProfile = Join-Path $env:LOCALAPPDATA 'DT/IndependentWorkbench/bava-tokenplan-new-test-design-workspace'
& $dtPython -B -X utf8 './tools/dt-client-poster-mvp/launch.py' --project $dtProject --engine './tools/psd-engine/engine.cjs' --node $dtNode --profile $dtProfile --port 8784 --foreground-token-plan
```

打开启动器回显的回环地址（例 `127.0.0.1:8784`）。在「模型连接」用界面提供的测试场景、配置语言用途，再到商品任务。此分支要求独立 `bava-tokenplan-new-test-design-` 配置和前台启动参数，API Key 只允许本机替身，真人点验可使用下文的改版本人模式。图片和视频的用途配置可以保留，真实生成适配仍待验。


## 改版工作台 · 本人点验

在主线代码使用单独的本人模式和空白本机配置。原预览仍通过原预览启动方式进入。将 PowerShell 打开在本项目根目录，并按上节设置现成的 Python、Node 和本机 PSD 依赖。

```powershell
$dtProject = (Get-Location).Path
$dtProfile = Join-Path $env:LOCALAPPDATA 'DT/IndependentWorkbench/bava-tokenplan-new-customer-redesign'
& $dtPython -B -X utf8 './tools/dt-client-poster-mvp/launch.py' --project $dtProject --engine './tools/psd-engine/engine.cjs' --node $dtNode --profile $dtProfile --port 8788 --foreground-token-plan --customer-model-workspace
```

1. 打开启动器回显的本机地址，在新版「模型连接」自行选择发行方与个人 Token Plan。
2. 在 Windows 本机「D&T 模型连接」窗口输入自己的 Key，并选择语言模型。关闭窗口可取消。该步骤没有模型请求。页面显示官方目录参考及本机选择状态，账号的模型权限由本次真实请求结果核实。当前两种个人套餐未接入按 Key 发现模型或额度的接口。
3. 返回原草稿，按业务填写事实并使用已有商品图。要同时制作海报、主图和详情页，选择三件套并补齐页面所需事实和证据。核对内容后点当前任务的开工按钮，在第二个 Windows 本机窗口核对字段，亲自确认请求。
4. 同一交互会话由已选语言模型发起受限工具调用。工作台本机执行卖点和设计 Skill，等待人工审校，再渲染、生成可编辑 PSD 并交接商城。商城收件可从该任务按同一版本领取。

两种套餐各自绑定固定 HTTPS 主机。阿里云百炼（北京）用 `token-plan.cn-beijing.maas.aliyuncs.com`，千问 AI 平台（中国）用 `token-plan.maas.qianwenaiapi.com`。不使用普通按量地址、用户自定义地址或静默切换。参考 [阿里云百炼使用规范](https://help.aliyun.com/zh/model-studio/token-plan-permissions-and-usage) 与 [千问 AI 平台通用接入](https://platform.qianwenai.com/docs/developer-guides/clients-and-developer-tools/other-tools)。

Windows 原生进程只在本次交互内持有 Key。浏览器和本机网页服务仅交换连接状态及任务标识，Key 仅以所选供应商的 HTTPS 鉴权头发送。出站确认窗列明商品名、已筛选文字事实、任务与版本标识、允许的工具以及必要的结果摘要。商品照片、PNG、PSD 和任务文件留在本机。当前工作台的本人模式没有图片或视频生成适配。用已有商品照片不要求配置图片或视频模型。

协议替身仅能以 `--customer-protocol-fixture` 显式启用，要求专用 `bava-tokenplan-new-test-customer-` profile 与固定回环 Chat Completions 地址。本人 profile 拒绝该参数。客户的原 8775 资料和连接留在原处；恢复旧草稿须另行确认本机任务绑定，始终单向，使用干净独立配置。

## 稳定开发线 · 客户本人点验

在同一 Git 下为稳定分支创建单独检出，首次运行一次即可。已有检出直接使用，不用重复创建。

```powershell
git worktree add '.local/stable-8775' stable/customer-entry-8775
Set-Location '.local/stable-8775'
$dtProject = (Get-Location).Path
$dtProfile = Join-Path $env:LOCALAPPDATA 'DT/IndependentWorkbench/bava-tokenplan-new-stable-workspace'
& $dtPython -B -X utf8 './tools/dt-client-poster-mvp/launch.py' --project $dtProject --engine './tools/psd-engine/engine.cjs' --node $dtNode --profile $dtProfile --port 8783 --foreground-token-plan
```

归档稳定线有原工作台「商品任务 → 接入我的模型」及本机确认窗。新商品需有效商品编号、原图、已核事实；做商品详情页时再补所需证据。真人点验由客户本人选受支持模型、在本机窗输入自己的个人 Key 并确认。旧资料不随归档复制；需要继续原任务请留在运行中的 8775。安装依赖、打开服务或合成测试均不会代客户真人点验。

## 本机资料位置

- 个人凭据只走原授权绑定的系统途径，账户设置和模型用量单独核对。工作台不要复用原 profile 当作测试目录。
- 获准原视频、原图、旧任务及原始回执从原资料位置查询。历史拆解锚点若需在归档版使用，可由资料授权人将同一历史原件放入其指定 profile 的 `private-fixtures/cn-bava-human-anchor.json`，原件摘要门禁仍保留。归档版的菲律宾竞品库存接件只复现合成路径，获准观测快照及绑定仍从原实例读取。
- 真店、发布、充值和把客户资料传给供应商均需该次授权。测试只能指向另起的测试端口与合成 profile。

## 复验

`node tools/psd-engine/test-synthetic.cjs` 做一次本机合成 PSD 可编辑文字层与回读检查。预览线的 `tests/workbench/verify-workbench.cjs` 接受显式新测试回环地址，在临时目录保留合成报告，避免把报告混进 Git。它会在指定工作台创建合成任务和模型配置，只对空白测试 profile 使用。岗位配置可用 `python -B scripts/build_codex_agents.py` 在本项目重建。
