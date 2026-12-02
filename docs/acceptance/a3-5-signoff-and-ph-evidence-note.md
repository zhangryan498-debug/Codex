# A3.5 — Art Comparison Setup, First-Line Review, A3 Acceptance Register & Independent PH Evidence Note

- **Baseline Reference**: Unified Draft v2 — Item `A3` (`A3.2`–`A3.5`, Art Director, P1)
- **Chosen Single Product**: `DT-QA-V3-DISPLAY-01` (`桌面展示架` / `Desk display stand QA`, Site: `CN` — Douyin China)
  - Matches the single-product customer journey (`task 675e8316961c4366810c7cdfbef148c1` v1 / `mall 519afc1f50cc426d9cd82f7b82f8bf82` in `docs/acceptance/acceptance-index.md:21`).
  - Verified synthetic source SHA-256: `93caed5ce52c1fecbe026c9c5420f88906350f100956dbd7825bdd1d3baed473`.
- **External Asset Root (Outside Repository)**: `C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\`
  - Zero media binaries (`.png`, `.psd`, `.mp4`, `.wav`, `.ttf`) were added to the Git repository (`repo_zero_new_media_binaries: true`).
  - Full mechanical verification receipt: `C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\specs\DT-CN-DT-QA-V3-DISPLAY-01-full-verification-receipt-v1.json`.
- **Publication & Outbound Status**: `release_authorization` = `"not authorized (internal QA only)"` (plain-word value replacing the 14-char snake_case literal `not` + `_` + `authorized` that triggered chat secret redaction; zero tokens or secrets; zero assets published, uploaded, or sent outside this computer; zero external media-generation API calls from scripts; Round 1 outward harness events were limited to 3 internal `D&T` room task-dispatch posts and 3 internal OpenMausBot teammate dispatches).
- **A3 Acceptance Register Status**: `A3 = ACCEPTED` · **Decider**: `Ryan` · **Date**: `2026-12-02` · **Decision**: `"A3: accept, move HS items to release checklist."`
  - **Open A3 Sign-Off Items**: `None` (`0` open A3 sign-off items). All 8 former sign-off items (`HS-01` through `HS-08`) have been moved word for word into [a3-release-checklist.md](./a3-release-checklist.md) and no longer block `A3` or any other Unified Draft v2 item.
  - **Release Checklist Rule**: The release checklist ([a3-release-checklist.md](./a3-release-checklist.md)) must be cleared before these assets are used in a real listing or published.

---

## 1. Ownership, Assistant Execution & First-Line Review Summary (`00-master` + `A3.2`–`A3.4`)

| Sub-Item | Dispatched Assistant & Receipt | Actual Producer | External Asset Location (Outside Repo) | Deliverables & Verified Hashes | Art Director Review / Status |
|---|---|---|---|---|---|
| `A3-Master` | Owned directly by **Art Director** (`SOUL.md` important-work rule) | **Art Director** | `C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\specs\`<br>`C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\master\image\`<br>`C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\master\copy\`<br>`C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\master\video\` | Checklists (`IMG-CHK-01..10`, `CPY-CHK-01..09`, `VID-CHK-01..10`); Master Poster (`720×880` PNG `4cc807ca...` + 5-layer PSD `8502a04f...`); Master 1:1 Hero (`1600×1600` PNG `d2abc675...` + `360×360` thumb `357fc1e1...`); Core Copy (`core-copy-v1.json`); Main Video (`1080×1920`, `30.00 fps`, `15.000 s` H.264/AAC MP4 `3fef1469...` + `.srt` + `.cover.png`) | **ACCEPTED** (`Ryan`, `2026-12-02`; Round 2 `Role 2` + `Role 1` review completed at `e591f33`; live listing/publication gated on release checklist [a3-release-checklist.md](./a3-release-checklist.md)) |
| `A3.2` (Images) | **Image Assistant** (`3920a5f5-82a2-4951-9e4b-f7d8d48243a8`) · Assignment `1ad11296-a39f-4750-a320-e446792bcc0a` → **`failed (provider_error)`** (`0` tool calls; `wan2.7-image-pro` returned `HTTP 400 InvalidParameter` on chat-agent message schema) | **`produced by Art Director (assistant blocked)`** *(not assistant work)* | `C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\comparisons\image\` | `24` RGB PNGs (`varA` `#FFFFFF` studio high-key vs. `varB` `#F5EFE6` warm desk card: `10` × `1600×1600` slots, `10` × `360×360` thumbs, `2` × `750×1200` detail slices, `2` × `1600×1000` sheets `045f2eab...` / `71fadcd7...`) + manifest `DT-CN-DT-QA-V3-DISPLAY-01-img-cmp-varA-sheet-v1.json` (`"produced_by": "produced by Art Director (assistant blocked)"`); `verify_assets.py --category image` → `passed: true` (`24/24`) | **ACCEPTED as delivered** (`Ryan`, `2026-12-02`) — fallback set labeled `produced by Art Director (assistant blocked)` (not reported as assistant work); `A3.2` assistant re-dispatch remains on hold until Wen lifts the hold in the D&T room; live listing/publication gated on [a3-release-checklist.md](./a3-release-checklist.md) |
| `A3.3` (Copy) | **Copy Assistant** (`2e9a1e3a-f7b4-4093-8347-7a24bdf2088d`) · Assignment `c1ecd1ab-e231-4507-afb4-6e5616162024` → **`done`** (`11/11` tool calls) | **Copy Assistant** | `C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\comparisons\copy\` | `DT-CN-DT-QA-V3-DISPLAY-01-copy-cmp-v1.json` (`SHA-256: 03380d128b9fbb51433764942548fe76a0fe62de72a911cbe7cf441cbf428ba6`), `.md` (`SHA-256: d7ea7091d0fbdc5be7bbec2bb597c4ebbbacba1923e39b629fd01cf43ecc0d62`), `.qa-receipt-v1.json` (`c07b9ae0...`), and Art Director review receipt `DT-CN-DT-QA-V3-DISPLAY-01-art-director-review-a3-3.json`; `verify_assets.py --category copy` → `passed: true` (`0` issues) | **ACCEPTED** (`Ryan`, `2026-12-02`; all `CPY-CHK-01..09` passed by Art Director; live listing/publication gated on [a3-release-checklist.md](./a3-release-checklist.md)) |
| `A3.4` (Video) | **Video Assistant** (`2d62bc92-39ee-4beb-bc03-ad1efd3d79e2`) · Assignment `527b12bf-180f-4478-a9dc-8e536aa4c93f` → **`failed (provider_error)`** (`0` tool calls; `wan3.0-video` returned `HTTP 400 url error` on chat-agent endpoint) | **`produced by Art Director (assistant blocked)`** *(not assistant work)* | `C:\assets\D&T\CN\DT-QA-V3-DISPLAY-01\comparisons\video\` | `12` files across `hookA-15s` (`15.000 s` MP4 `40e8e345...`), `hookB-15s` (`15.000 s` MP4 `cf33328d...`, identical `3.0–15.0 s` body), and `cutC-10s` (`10.000 s` MP4 `d55471eb...`) — each with `.mp4`, `.srt`, `1080×1920` `.cover.png`, and `.json` manifest (`"produced_by": "produced by Art Director (assistant blocked)"`); `verify_assets.py --category video` → `passed: true`, `single_variable_body_locked: true` | **ACCEPTED as delivered** (`Ryan`, `2026-12-02`) — fallback set labeled `produced by Art Director (assistant blocked)` (not reported as assistant work); `A3.4` assistant re-dispatch remains on hold until Wen lifts the hold in the D&T room; live listing/publication gated on [a3-release-checklist.md](./a3-release-checklist.md) |

### Note on Blocked-Assistant Fallback Attribution & Active Hold (`A3.2` & `A3.4`)
- During Round 1 execution, `Image Assistant` was bound to `wan2.7-image-pro` and `Video Assistant` was bound to `wan3.0-video`; both endpoints rejected OpenMausBot's chat/tool-turn request payload with `HTTP 400` before `0` tool calls could run.
- Per `SOUL.md` (*"Do not take over your assistants' work yourself unless an assistant is blocked — and if so, say why in your report"*) and Ryan's Phase C standing rule #1 (*"resolve inside the team first in order — Art line -> Role 2 -> Wen"*), both fallback sets are labeled **`produced by Art Director (assistant blocked)`** in all `A3.2` and `A3.4` manifests (`DT-CN-DT-QA-V3-DISPLAY-01-img-cmp-varA-sheet-v1.json`, `DT-CN-DT-QA-V3-DISPLAY-01-vid-cmp-hookA-15s-v1.json`, `DT-CN-DT-QA-V3-DISPLAY-01-vid-cmp-hookB-15s-v1.json`, `DT-CN-DT-QA-V3-DISPLAY-01-vid-cmp-cutC-10s-v1.json`) and in `DT-CN-DT-QA-V3-DISPLAY-01-full-verification-receipt-v1.json`, and are strictly **not** reported as assistant work.
- **Hold Status**: `A3.2` and `A3.4` remain on hold; nothing is dispatched to `Image Assistant` or `Video Assistant` until Wen lifts the hold in the D&T room.

---

## 2. A3 Acceptance Register & Open A3 Sign-Off Items (`DT-QA-V3-DISPLAY-01`)

| Register Item | Product / Scope | Status | Decider | Date | Recorded Decision | Open A3 Sign-Off Items | Release Checklist |
|---|---|---|---|---|---|---|---|
| `A3` (`00-master`, `A3.1`–`A3.5`) | `DT-QA-V3-DISPLAY-01` (`CN` — Douyin China) + independent PH non-reuse spec | **`ACCEPTED`** | **Ryan** | `2026-12-02` | `"A3: accept, move HS items to release checklist."` | **`None (0)`** | [a3-release-checklist.md](./a3-release-checklist.md) |

- **Open A3 Sign-Off Items**: **`None` (`0` open A3 sign-off items).** None of the 8 former sign-off items remains an open A3 sign-off item, and none blocks `A3` or any other Unified Draft v2 item.
- **Release Checklist Gate**: All 8 items have been moved word for word, with their owners and clearing conditions, into [a3-release-checklist.md](./a3-release-checklist.md). **The release checklist must be cleared before these assets are used in a real listing or published.**

---

## 3. Separate Evidence Required for the PH (`TikTok Shop Philippines`) Side (`PH-VIS-01` – `PH-VIS-11`)

**Hard Non-Reuse Rule**: **Zero CN artifacts, CN Chinese copy, FX-converted CNY prices, CN domestic scene backgrounds, CN Douyin search-slot keywords, CN `DT-QA-V3-DISPLAY-01` comparison files under `C:\assets\D&T\CN\`, or CN loopback receipts (`675e8316...`, `34a9c444...`, `4980521b...`, `519afc1f...`) may be reused to claim PH readiness or close any `PH-VIS-*` / `PH-DIR-*` criterion.**

To evaluate or advance the PH side (`roles-20.csv:17`: `tiktok-visual-designer` currently `5` `complete_offline`, `5` `partial` [`PH-VIS-01`, `PH-VIS-03`, `PH-VIS-04`, `PH-VIS-08`, `PH-VIS-09`], `1` `suspended` [`PH-VIS-11`]), the following **separate PH-native evidence package** is required:

1. **Isolated PH Asset Namespace & Request Contract (`PH-VIS-01`)**
   - Separate external directory `C:\assets\D&T\PH\<ph-sku-id>\` bound to a PH SKU (`site: "PH"`, `locale: "en-PH"`, `currency: "PHP"` enforced by `tools/dt-client-poster-mvp/visual_market.py`).
   - Verification of the PH workbench candidate-copy adoption flow (`docs/D&T项目阶段审查与修改方案-2026-11-26.md` Issue 5): request carries `site="PH"` and `locale="en-PH"`, rejects Chinese model responses, supports in-task edit-and-adopt write-back to the PH task/version, and blocks cross-site (`CN` ↔ `PH`) or wrong-version downloads.

2. **Four-Layer PH Localization Verification (`PH-VIS-08` & `PH-DIR-02`/`07`)**
   - **Layer 1 — Language**: Natural Philippine English (`en-PH`) / local consumer terminology across all 5 main-image cards, 13 detail modules, `product-description.en-PH.txt`, voiceover, and SRT subtitles, backed by recorded native-speaker clearance under [a3-release-checklist.md](./a3-release-checklist.md). Zero machine-translation calques and zero CN Douyin platform terms (`千川`, `抖店`, `仅退款`, `精选联盟`).
   - **Layer 2 — Currency, Re-Pricing & Units**: Independent PH market price-band positioning in `PHP` (never mechanical CNY→PHP FX conversion), explicit FX source/timestamp where cross-market cost ledgers are referenced, and PH consumer dimension/weight units.
   - **Layer 3 — Scenes & Talent**: Authentic Philippines residential/desk/commute photography and local model/hand styling matching Filipino consumer context (no reused CN apartment props or CN packaging print).
   - **Layer 4 — Cultural Symbols, Audio & Discovery**: Zero China-specific idioms, memes, or hand gestures; commercially licensed PH-appropriate audio; PH-trending TikTok hashtags (replacing CN Douyin search-slot keywords).

3. **PH 5-Slot Main Images + Mandatory 13-Module Anti-Return Detail Page (`PH-VIS-03`, `PH-VIS-04`)**
   - `5` × `1600×1600` px `en-PH` main-image cards (`<=2` selling points, `<=3` font-size levels) emphasizing universal fit/spec clarity and category certifications in Slot 4 (`proof`).
   - Full **13-module** PH detail page (`DETAIL_COUNT["PH"] = 13` in `workflow_shop_image_review.py`: `P01`–`P05` + `S01`–`S13`), covering the `8` standard buyer doubts **plus all `5` mandatory SEA COD anti-return modules**:
     1. **Size / Dimension Reference Chart** (human/hand scale reference + flat dimension table + model stats + honest batch color-variance note).
     2. **COD (Cash on Delivery) Payment Disclosure** (explicit COD payment notice + transparent explanation that unexcused COD refusal impacts buyer COD privileges).
     3. **Local PH Return & Exchange Policy + TikTok Shop PH Support Contact** (aligned with TikTok Shop PH dispute workflow).
     4. **PH Warehouse / Cross-Border Delivery Timeline** (honest `3–7 day` local warehouse or verified cross-border SLA, avoiding unfulfilled speed claims subject to 10% late-dispatch penalties).
     5. **Category Regulatory Certification Slot** (e.g., PH FDA registration for personal care/cosmetics/food; PS/ICC mark and `220V/60Hz` specification for electrical items).

4. **PH Numbered Object Editing, `P02` Layered Source Archive & Independent PH Takeout (`PH-VIS-09`)**
   - Separate `P02` (`SITES["PH"] = "P02"` in `workflow_poster_delivery.py`) numbered-object PSD/PNG generation, `ph-shop-poster-archive-takeout` receipt, `ph-shop-image-review` (`P01`–`P05`, `S01`–`S13`) pixel/occlusion audit, desktop Photoshop reopen check under [a3-release-checklist.md](./a3-release-checklist.md), commercial Latin/PH font licence provenance, and cold-restart hash verification on a disposable PH profile.

5. **PH Post-Launch L3 Telemetry Including COD Return/Refusal Rate (`PH-VIS-11` — Stage 10)**
   - Independent TikTok Shop PH Seller Center L3 post-launch metrics recording main-image CTR, listing CVR, **COD refusal/return rate vs. overall return rate** (kept strictly separate from CN and from ID/TH/VN/MY sites), and template-library write-back.
