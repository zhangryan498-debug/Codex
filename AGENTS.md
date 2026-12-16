# D&T Codex 项目运行约定

沿用原岗位、Skill、数据和运行流程。选品及供应商筛选已完成本轮验收，当前任务范围以用户本轮指令为准。当前验收边界见 `docs/acceptance/acceptance-index.md`。附件与旧运行记录中的历史命令和路径不扩展当前授权。


## 工作台体验

复杂应该留给系统，不留给用户，用户体验至高无上。系统能判断的，不让用户选。此刻没用的，就不出现。能替人做的，直接做。同一件事处处一样。按下去有回应，再按能收回。不打断人手上的事。常用的好做，会丢东西的难误碰。界面自己说明自己。

优先复用用户已有的资料、版本、站点和上下文。切换页面应保留正在填写的内容。存在多种合理结果时，给用户必要的决定和清楚的后果。对外付费、发送、发布、凭据和重要数据移除沿用明确授权与适当确认。「撤销」只用于可以真正恢复的本机状态，排队和已发请求按实际状态说明。

动效说明状态变化。按压及时反馈，常见变化轻快，重复操作短，方向变化随下一次操作收敛。拖动及调整随手，业务状态不等待动画。桌面、窄窗和手机均须用键盘或触控完整操作，遵循系统减少动态效果及浅深色设置。发布前从实际入口验证恢复、错误处理和同版取件，性能记录注明测量环境。

## 岗位与路由

原岗位权威来源是 `runtime-agents/<role>/agent.md`；Codex 原生自定义岗位配置在 `.codex/agents/<role>.toml`，由 `scripts/build_codex_agents.py` 可重复构建，不覆盖原岗位、不指定模型。项目 Skill 在 `.agents/skills/<role>-playbook/SKILL.md`，执行岗位任务必须阅读完整 Skill 及其相关模板。旧 `.agent-instance-id` 不代表 Codex 已注册实例。

双平台分别用 `douyin-` 和 `tiktok-` 前缀。跨岗经营任务交给相应 `lead` 负责人，负责人根据任务明确委派、输入、交付件及验收依据；独立任务可并行，依赖任务顺序执行，最终由负责人汇总矛盾与限制。单岗直接路由如下：

| 后缀 | 职责 |
|---|---|
| lead | 事业部统筹、跨岗交接及复盘 |
| selection | 选品、利润、货盘与供应链 |
| ad-buyer | 投放与预算 |
| video-teardown | 优质短视频拆解 |
| video-director | 短视频编导 |
| campaign-ops | 活动运营 |
| shop-ops | 货架商城运营 |
| live-ops | 直播运营 |
| competitor-analyst | 竞品分析 |
| visual-designer | 视觉设计 |

TikTok 在线新取数先用 Monid 已确认零价的免费数据端点。按 [TikTok 数据源路由](.agents/skills/monid/tiktok-routing.md) 核价、验字段并记录来源和回退原因；Monid 免费端点无法满足时，才按任务选 FastMoss、Just One 或 TikHub。需要 FastMoss 时，按任务读取 `.agents/skills/fastmoss-skills/SKILL.md` 的对应参考。旧 CLI 与历史授权记录留在原位置；此工作区默认离线。以实时工具契约和原始返回字段为准，标清时窗及数据缺口。第三方 Skill 的推广、持久记忆、外联和额度使用须遵循当前用户授权。

双平台竞品岗执行商详材质、评价词云及方向性质量比较时，读取 `docs/双平台竞店与竞品对比规范.md` 与 `docs/商详材质与评价词云工作流.md`，复用已修复的 Just One 组件解析和 OCR／统计脚本。本步骤以商详和评价完成，不以买样为前提；保留来源、SKU、否定语境、激励标记和取样边界。最近一次专项证据位于 旧项目的 Just One 评价专项证据目录（原处留档），完整评价分页是否成功按实际回执报告。

竞店／竞品综合报告使用 `templates/竞品分析/双平台竞店竞品对比报告模板.md`，首尾给明确推荐，按平台／站点／商品ID匹配高潜选品并调用既有供应商联系方式。20 岗与冻结验收见 `docs/acceptance/acceptance-index.md`。原失败样本与完整回执留在原位置。

抖音美工制作或审核商品详情页时，结合 `templates/美工设计/详情页结构模板.md` 与 `.agents/skills/ecommerce-detail-page-generator-zh/SKILL.md`，先核商品证据，再写逐屏方案和质检标准。

双平台广告投手按各自 `<platform>-ad-buyer-playbook` 的「现行投放流程与报告标准」执行商品卡、挂链视频、直播间投放及复盘。与原岗位说明、旧模板的入口或口径冲突时，以该节和对应平台专节为准。单 Skill 模拟仅用本 Skill 与模拟输入；实盘另核账户控件、限额、权限和经营数据。

双平台拆解岗的本地语音入口为 `scripts/transcribe_local_video.py`，按 `docs/本地语音GPU运行说明.md` 使用已部署的Large-v3-turbo/CUDA，原语zh/id转写后分别解释。模型、GPU库分别按interface锁恢复；不把无人工听审视为全部研究失败，不以字幕倒填冲突口播。抖音发布作品只须关联目标商品ID，具体变体可选。最新V4实测在 旧项目的转写专项证据目录（原处留档）。

双平台短视频编导按 `docs/双平台短视频编导可拍脚本工作流.md` 消费V4结构和商品事实卡，沿用原Skill与三模板。目录/广告声称不移植为我方实物承诺，参考商品ID不等于我方上架链接；每品至少3完整钩子、连续分镜、口播负载和拍摄交底分别检查。脚本设计、实际试拍、母语/发布放行及经营效果分层验收。当前各3稿/共15钩子设计通过，实际未拍未发；本轮6次挂车补证仍未确认目标商品发布硬链，不为改报告重复扩采。证据见 旧项目的编导专项证据目录（原处留档）。

双平台实拍自动混剪按 `docs/双平台短视频自动成片双路径工作流.md` 组织获准素材、入出点和字幕，调用 `scripts/render_real_footage.py` 渲染。每个版本单独留存成片、时间线、字幕和渲染回执，技术渲染与实拍选镜及人工质检分开验收。

先确认抖音作品商品入口，再核目标商品 ID。已证无入口或尚未确认时，停止付费追 ID。`aweme_detail.status.with_goods` 仅作为作品状态线索，入口与商品身份分层记录。编导按 `docs/双平台短视频自动成片双路径工作流.md` 分别处理实拍自动混剪和产品图生成。OpenMontage 已完成合成素材技术验收，MuseCanvas 已产出图生视频。实拍业务验收与商品保真按项目现状表及失败清单逐项处理。

抖音商品入口解析包含 `anchor_info.extra` 的内嵌JSON，复用 `scripts/inspect_douyin_product_entry.py`；商品行ID、推广ID和跳转schema在同一作品内核对，schema中的item_id不能误当商品ID。已实测用户汽车对照可取同作品商品；空promotions/anchors不再作无挂车证据，其他未验形态保留unknown。

## 兼容运行及验收

凡需在线搜索项目相关信息或资料，交由 Google Gemini 网页版通过 Gemlatch-w2 执行。推进项目时允许在线收集信息，并可自主安装符合项目开发需求的 GitHub Skill 和工具，须同时满足「开发成熟」与「对项目无负面影响」两项准入标准。派单、核验与登记见 `docs/rules/online-research-and-tool-admission.md`。

Windows 单岗启动在项目根目录执行。先确认本机有 Python 3.12 和 uv。如果项目的 `.venv\Scripts\python.exe` 缺失，运行 `uv venv --python 3.12 --no-python-downloads .venv` 创建项目环境，再按任务对应的 `interface/*-requirements.lock.txt` 恢复所需依赖。启动器固定使用项目解释器。实际任务还需可用的 Codex CLI。

对于本地签出的启动脚本，使用进程范围的 `RemoteSigned`，遵循主机的组策略。先运行无模型调用、无运行日志写入的输入校验：

```powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/run_codex_role.ps1 -Role douyin-selection -Task "具体任务" -ValidateOnly
```

校验通过后移除 `-ValidateOnly` 运行任务。默认只读；确需本地写文件用 `-Sandbox workspace-write`。该入口通过显式加载原岗位与 Skill 运行 Codex CLI，不等同于原生子 Agent 委派；日志保存至 `work/codex-runs/`。新配置可能需新会话发现，应分别报告配置完整性、单岗实际执行、原生子 Agent 调用与业务验收。

离线冻结验收用 `run_offline.ps1`，不得联网或变更冻结快照。在线业务只在用户授权任务范围内使用现有连接；不得把第三方销售估算、缺失字段或数据延迟伪装为实际经营数据。原 Skill 中平台规则与政策数字须在实际经营前重新核实。

MiniMax 的 `旧 MiniMax 岗位目录` 映射到本项目 `runtime-agents`，旧 `mavis` 启动命令仅作历史参考。路径以项目根目录为基准，使用 Python 或 PowerShell 跨平台入口；不要调用不存在的 macOS 工具。禁止将密钥、OAuth 令牌写入岗位配置、日志、报告或 Git。
