# O5 offline ad-buyer replay results

**11 passed, 0 failed, 0 timed out.** Seven rows retain the approved map classifications. All 18 criteria remain `partial`. This run supplies bounded simulation evidence for the mapped checks. Closing evidence remains as specified in the [approved map](o5-adbuyer-replay-map.md).

## Integrated revision

Local branch `feat/v2-o5-adbuyer-replay` in `C:/Users/Administrator/Documents/D&T/.local/v2-o5-adbuyer-replay`. Replay base and A4 resolution commit `34839b07c7fe7e4c23317cff73f50438021a3be0`. Main base `88b3b1dfb66f9661220d4fd16b10939167430988`. A2 criterion source `59d33bf53ba3dd99e32e12b691f701eaf7992627` read for comparison.

| Item | Approved source | Integrated commit |
| --- | --- | --- |
| F4 | `0bbd789bc0fe4be84112784655ceadb81e10d122` | `0bbd789bc0fe4be84112784655ceadb81e10d122` (branch base) |
| F1 #1 | `03f9f19b39f02fa428985043270cfbeeee532494` | `98f6682a8c900a6111cba6d0cf5abdc4d0b1d325` |
| F2 #2 | `e5045550085152ca3f1ef4c9735a66e8ab60fdce` | `79a8244e4afb4cf2297c4b50ac72c0d25d6cc8c9` |
| F3 #3 | `25487acdeeb165a672534f17f4dc65f8dafdfcbe` | `fe7887ea10d027a3e25ecc6a9c8046a6cf21eaca` |
| F5 initial | `6e311e20c223a343d9544c7929b4d70720a8fa78` | `97ada13b01a968b75725a222e0e48a5f485e96df` |
| F5 correction | `35dbed004224d799fe2467815136ba4cd170df49` | `4f31c42cdd83904b68acb9980d8dc85e3d5a1fe2` |
| O5 map initial | `7aa681b69ac94b06d628a4e4003f93432573aff3` | `5d4107ee95d25671aa3c3bcef02322a3b248d1fb` |
| O5 map correction | `2936ea02412ff395c1445902146a6eb4d5952b34` | `d670f8a4ed957a854eb586cd53d83f7cd75ebeba` |
| A4 | `63f940ee785289e25caed04d6bb0fd4dd1d3b1e1` | `34839b07c7fe7e4c23317cff73f50438021a3be0` |

- F1 and F3 source IDs are recorded in the integrated cherry-pick trailers. The original PR #1–3 commit objects are unavailable in this checkout. F2 was integrated from the cached PR export. The original and integrated verifier blob IDs are `e2b7371ac709b58d588380ac45c7732c7a4f6f9e` and `ccd71ea48387879be27020acab3cda75f4b79309`, matching the export.
- On resumption, HEAD was `d670f8a4ed957a854eb586cd53d83f7cd75ebeba` and `CHERRY_PICK_HEAD` was `63f940ee785289e25caed04d6bb0fd4dd1d3b1e1`. The README was the sole unmerged path. Before and after the cherry-pick, the runner matched approved A4 byte for byte. The completed README preserves the F4 text byte for byte as a prefix, has one shared environment paragraph, and appends the exact A4 runner section. F4, A4 and reconciled README Git blobs are `afed74e47a7cbaf7a427a25a3a818b611141c6e6`, `195dd6badad9f513647e64d9056d24e993e4e0d0` and `c87486e0308752f5de5730436aecd4d4bdf0e91b`. The cherry-pick completed at 19:22:56 WIB on 2026-12-02 and its whitespace check passed.

## Dataset pins

| Key | Dataset | SHA-256 |
| --- | --- | --- |
| CN | Approved external `douyin/fixture.json`, CN / CNY / Asia/Shanghai, pure simulation | `ab5247fe906f1a03eb355e1da12b0c31df21a22efa9ea3dda7562827fdc652f0` |
| ID | Approved external `tiktok/fixture.json`, ID / IDR / Asia/Jakarta, pure simulation. Preflight and eligibility only. | `101cde5668fd8ccd32aa1802a083d64e2c95e494802dbf2bdd7470d7941a6bc4` |
| PERIOD source | `tools/dt-client-poster-mvp/workflow_ads.py` at `88b3b1dfb66f9661220d4fd16b10939167430988`, lines 32–85. Worktree source bytes match. | `0462f5a39bd7ab3f6ab2c701dbd44a2731d149f4cf2b88cc2eb6ff27f88f64ea` |
| PERIOD-CN | `_example("CN")` canonical payload, CNY / Asia/Shanghai | `22e465334a22ca09cb4de48e81155d9fecdcee85d65f941a732d2c6013a06155` |
| PERIOD-PH | `_example("PH")` canonical payload, PHP / Asia/Manila | `a9d8129f70b836b4a5bb90a5ba28cd6ca151240e4fbb335cf6387a1c1e674a74` |

CN and ID are read from the exact external paths in the approved map. The checks validate bytes before parsing. CN fixture checks use the local advertising decision contract for eligible arithmetic and risk logic. The four PERIOD checks call the existing `ad-period-review` workflow directly. It validates the decision contract SHA-256 `b901261a5706415c86ad112c809c91ba39ba599caa210a0bbee574429887c5c0` and produces source and output receipts.

## Execution

From the isolated worktree root, the parent command below used Python 3.12.14. It allocates a fresh receipt directory on each run. The 30-second timeout applies to each child check. Individual commands below identify the recorded run.

```powershell
$o5Python = 'C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py all
```

- Round 2 run `20261202T125656122108Z` began at 19:56:56 WIB on 2026-12-02. [Replay script](../../work/o5-adbuyer-replay/check_o5.py) SHA-256 `5dad665cb7f914ac6af85c78a3a8f9981a99765b9e524958f4a6b74879df9716`. [Process receipts](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/receipts.json) SHA-256 `590c0b331422a7409e07cf930f1181b8719e468ba5a7e935ab09ff836780cd52`. The manifest records the exact executable, exit, duration and log SHA-256 for each check. The script and logs are local `work/` evidence in this worktree.
- [A4 preflight](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/preflight.log) exited 0. Python, Node, Pillow, Playwright and pngjs directories, and Chrome executable were found. The project venv and `faster_whisper` were absent. The approved A4 10-second runner executed the F4 read-only registry/temp guard successfully with 8788 in the protected set. Remaining A4 suite execution is outside this offline run. The Python replay blocks socket calls. The Node preflight reads the registry and checks the temp path. All four workflow receipts record zero model, shop and external API calls.

| A2 row | Criterion | Dataset key (SHA-256 above) | Command | Exit | Result | Evidence | Observed output |
| ---: | --- | --- | --- | ---: | --- | --- | --- |
| 23 | CN-AD-02 · 测品跑品和试验入场 | CN | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py CN-AD-02 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-02.log) | Mature ROI 5.2 and 3.7 against target 4.6 and break-even 4.2. A holds pending marginal evidence and control limits. C pauses. |
| 24 | CN-AD-04 · 商品卡计划及经营入口 | CN | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py CN-AD-04 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-04.log) | `DY-CARD-07`. Gross ROI 5.5. CNY 185 before and CNY 35 after ad spend. |
| 25 | CN-AD-05 · 挂链视频计划、素材审核和定向 | CN | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py CN-AD-05 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-05.log) | A and B were eligible. Click-to-pay was 5.00% and 1.67%. C excluded for expired rights and unverified binding. Its conversion is null. |
| 26 | CN-AD-06 · 直播全域、起量和视频追投 | CN | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py CN-AD-06 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-06.log) | Observed complete-window ROI 5.5 and 5.6. Whole-room ramp-up and video A boost map to separate options with a CNY 28 single-addition cap. |
| 27 | CN-AD-07 · 乘方模式、切换及综合成本 | CN | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py CN-AD-07 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-07.log) | Net and ad windows end at 20:30. The comprehensive-cost window ends at 20:45. Verified comprehensive ROI is null. |
| 28 | CN-AD-08 · 品广独立花费及触达 | CN | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py CN-AD-08 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-08.log) | CNY 75 brand spend and 1,080 reach are separate from CNY 310 performance spend. Brand incremental ROI is null. |
| 29 | CN-AD-10 · 逐窗盯盘、风控和调参回退 | CN | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py CN-AD-10 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-10.log) | The 20:15 pause records `hard_risk_or_unverified_product_change`. The isolated complete-data check pauses on stock 22 below 40 with `inventory_below_stop`. The 20:20 missing return and 20:25 stopped window record the same stock reason and null ROI. The stopped window has observed zero spend. |
| 30 | CN-AD-12 · 日周月经营报表、竞投监控及真实增量 | PERIOD-CN + CN | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py CN-AD-12 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-12.log) · [workflow receipt](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/CN-AD-12/ad-period-review-receipt.json) | Two CNY days, 14,500 gross / 3,000 spend, separate shop 21,000 (minor units). Search payments +6 as efficiency fell from 0.80% to 0.75%. The causal estimate is null. |
| 42 | PH-AD-04 · Product GMV Max 商品卡及短视频 | PERIOD-PH | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py PH-AD-04 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/PH-AD-04.log) · [workflow receipt](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/PH-AD-04/ad-period-review-receipt.json) | `PH-SIM-PLAN` bound to `PH-SIM-PRODUCT` under Product GMV Max. Two mature windows, ROI 5.0 and 4.75. |
| 47 | PH-AD-10 · 盯盘、预算、库存和调参回退 | PERIOD-PH | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py PH-AD-10 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/PH-AD-10.log) · [workflow receipt](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/PH-AD-10/ad-period-review-receipt.json) | Budget utilization 12.5% and 32.5%. Available budget was 8,250 and 6,350 PHP minor units. Stock 38 against floor 20 in both windows. Both hold. |
| 48 | PH-AD-12 · 日周月报、竞投监控和增量 | PERIOD-PH | `& $o5Python -I -B -X utf8 work/o5-adbuyer-replay/check_o5.py PH-AD-12 20261202T125656122108Z` | 0 | PASS | [log](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/PH-AD-12.log) · [workflow receipt](../../work/o5-adbuyer-replay/runs/20261202T125656122108Z/PH-AD-12/ad-period-review-receipt.json) | Two PHP days, 14,500 gross and 3,000 spend. Independent shop total 21,000 (minor units). Causal estimate null. |

## Carried rows

| A2 row | ID | Criterion | Offline classification | Existing input and check, or reason | A2 closing evidence still required |
| ---: | --- | --- | --- | --- | --- |
| 22 | CN-AD-01 | 需求接收、策略和前置准入 | needs new evidence | The CN fixture assumes permissions. A product qualification record and time-stamped account scopes are needed to judge admission. | Admission record bound to one product ID: account role and permission scopes read back (time-stamped), product ad qualification status, the brief/strategy and the go/no-go with its reason |
| 40 | PH-AD-01 | PH需求接收及账户准入 | needs new evidence | PERIOD PH supplies synthetic account/shop IDs without role scopes, product qualification or a verified Shop link. Admission needs a dated permission record. | Account role/scopes and Shop link read back for PH (time-stamped, Asia/Manila), product qualification and the go/no-go with its reason |
| 41 | PH-AD-02 | 投放前履约体检及现金流 | needs new evidence | PERIOD PH marks fulfillment and cash-flow risk clear. A prelaunch same-SKU record needs shipping, COD refusal/returns, ad balance and settlement timing. | Seller Center fulfillment readback (on-time shipping, COD refusal/return rate, sellable stock) and cash-flow inputs (ad balance, COD settlement timing) for the same SKU before launch |
| 43 | PH-AD-05 | 挂链视频及Spark/联盟创意池 | needs new evidence | The creative custody example has empty grant dates, upstream receipt and creative hash. A populated PH grant/pool-to-plan record is needed. | Spark authorization records with creator consent and validity, pool membership, and the plan ID they feed |
| 44 | PH-AD-06 | LIVE GMV Max Target ROI | not replayable | PERIOD PH contains a product plan. The available TikTok live JSON uses Indonesia, IDR and Jakarta time. Neither supplies a PH Target ROI live session. | Plan readback with Target ROI for a dated session and observed ROI by window |
| 45 | PH-AD-07 | Max Delivery 冲量、止损与回退 | not replayable | The Max Delivery reserve and loss-limit cases in ID use IDR and Indonesia account minimums. No PH mode transition, triggering window and rollback sequence identified. | Stop-loss set before launch, triggering observation, stop/rollback record and the following window |
| 46 | PH-AD-08 | 品广独立触达及成本 | not replayable | ID includes brand spend/reach for Indonesia. PERIOD PH has performance spend only. Combining these would mix sites and currencies. | Account readback of brand reach and cost for a window, separate from GMV Max spend in the same window |

## Frozen acceptance and limits

The following four tracked files matched main and the integrated worktree byte for byte. The ledger has 217 distinct IDs, **133 complete_offline / 68 partial / 15 suspended / 1 criteria_pending**. The A2 row number, ID, title and closing evidence match for all 18 map rows. The carryover rows above are copied verbatim from the approved map.

- [acceptance-index.md](acceptance-index.md) `aedcb96e4abab89087871ebfc90673c22ab7e701f804339a2eb0251ff3b23fc4`
- [functions-217.csv](functions-217.csv) `accc20c384a70d3a025d78eaae8bbbf53bcbd037d36d8b31f89eb5eeeb7861e0`
- [roles-20.csv](roles-20.csv) `ceceb56eb0ed8cb6701cf3a994a4ee1401c22a0671cd5f90e568b3fb440dc170`
- [v16-open-items-84.csv](v16-open-items-84.csv) `3f604375858b63c7baa669b89e7608d88c45bbff730f51ca269968fb9436ba11`

Raw `data-pipeline/snapshots` dependencies are **not verified: snapshot absent** in the project root and isolated worktree. Account permissions, live placements and audit readbacks, boost and rollback receipts, longer reporting series, competitor observations and causal increment still require the mapped closing evidence.

## Evidence cross-check and handoff

Backend Assistant's read-only cross-check was dispatched under `7d40a54d-5026-408e-8cce-9ef6bd89f5a4` in `f8338c47-b78d-4930-be14-c60574ac6a8e`. Its actual D&T start receipt at 19:04 WIB named the approved map as the first read. Its 19:08 WIB result reached the same assignment thread after the room declined its post. I verified the fixture hashes and metadata, approved map revision, and 18-row inventory independently before execution.

Framework Builder & Reviewer (Role 1) owns the first audit in round 2. That audit verifies the corrected replay evidence and gates the handoff to Role 2.
