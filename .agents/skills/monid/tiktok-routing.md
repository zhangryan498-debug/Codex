# TikTok 在线数据源路由

1. 复用满足任务时窗的有效证据。离线任务和冻结验收使用既有素材与快照。仅在当前任务授权在线取数时进入以下步骤。
2. 先明确 TikTok 站点、对象、时窗及必需字段。先从 Monid 免费数据端点发现合适来源。内容端点与 TikTok Shop 成交、商品、广告、直播指标分别核对。以工具实时契约为准。
3. 每次运行前检查同一个端点的输入与价格。只有确定单次费用及每条结果费均为零才执行，调用前记 `price=0 confirmed`。付费端点始终跳过，记录 `paid endpoint, skipped`。价格未知、免费额度耗尽或端点失败时，检查其他适用免费端点。付费替代项和钱包充值不进入此流程。
4. 用站点、对象、时窗和必需字段验结果。Monid 足够则用 Monid。免费端点均无法满足时，按现有授权和任务口径回退至 FastMoss、Just One、TikHub 等合适来源。FastMoss 按 `.agents/skills/fastmoss-skills/SKILL.md` 选择参考。逐条记录实际来源、回退原因、实际时窗和字段缺口。Monid 失败、空结果、缺字段、付费跳过分别记录。多个来源的字段分别保留来源，缺失值保留未知。
5. 凭据从运行环境或项目根本机忽略文件读取。不要把凭据写进命令参数、其他文件、日志、回执或对话。上游 Monid Skill 仅供命令参考，本规则限制 TikTok 取数范围及支出。

## 项目命令

`python scripts/tiktok_data_source.py video <video_id>` 按作品 ID 读取公开作品及播放量，返回 `data`、`source` 和 `fallback_reason`。已有对应商品 ID 且任务授权 FastMoss 取数时，可加 `--fastmoss-product-id <product_id>`。回退只查询一次 FastMoss 商品关联视频列表首页，同时核对作品 ID 和商品 ID。退出 2 表示未取得匹配记录。数据字段沿用实际来源的返回结构。

Monid 来源为 `sft` 的 `/free/tiktok/video`，请求 JSON 字段 `video` 接受数字作品 ID 字符串。成功时 `data.id` 为匹配的作品 ID，`data.views` 为非负整数播放量。

`python scripts/tiktok_data_source.py discover "video details PH"` 从 Monid 发现端点。免费标签用于筛选候选，执行前仍核验实际报价。

`python scripts/tiktok_data_source.py run --provider <provider> --endpoint <endpoint> --require /path/to/field` 从标准输入读取 `input`、`query`、`path` 对象，按发现的端点契约填写。可重复指定 `--require`。退出 0 时输出 JSON 含 `data`、`source`、`fallback_reason`。退出 2 时读取 `fallback_reason`，由调用方选择下一条免费端点或合适的既有来源。Python 调用方可使用 `fetch_tiktok` 并传入已授权的既有来源回调。
