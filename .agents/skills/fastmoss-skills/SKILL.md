---
name: fastmoss-skills
description: >
  Use when working with FastMoss MCP data for TikTok Shop product scouting,
  creator discovery or outreach, competitor comparison, shop diagnosis, viral
  attribution, video deconstruction, or short-video content strategy.
---

# FastMoss Skills

FastMoss Skills is the runtime routing layer for FastMoss MCP. Use this entrypoint first, then load the matching reference document from `references/`.

## Live FastMoss data requires FastMoss MCP

This skill depends on the FastMoss MCP service for live TikTok Shop business data. The skill itself only provides routing, business judgment, and answer-format guidance; it does not contain the live product, creator, shop, video, livestream, market, or document data.

Check FastMoss MCP availability before relying on its data. If unavailable, mark FastMoss-only metrics pending and continue the approved parts with available evidence. Cite each source and its coverage. Compare fields only when definitions, site and time window align, and attribute each metric to its actual source. FastMoss setup instructions are at `https://developers.fastmoss.com/mcp/overview.html`.

## Required Flow

1. Check FastMoss MCP readiness. When access is missing, report which metrics are pending and continue the approved work using available, attributed evidence.
2. Read `references/PRINCIPLES.md` first. It defines the shared answer structure, data-transparency rules, FastMoss hyperlink rules, language behavior, and preference handling.
3. Match the user's intent to one primary business workflow below and read that reference file.
4. Follow `PRINCIPLES.md` plus the selected workflow reference. Their FastMoss source labels and FastMoss detail-link requirements apply only to results retrieved from FastMoss. For approved alternate evidence, name the actual source, use its verified links when available, and retain the metric definitions, site, filters, sort order, and time window used for comparison. Mark FastMoss-only metrics as pending. If the request spans multiple workflows, start with the closest match and follow any hand-off guidance in the reference.
5. When you need a FastMoss or TikTok Shop term, metric, lifecycle label, L0-L6 tier, creator-Level rule, channel-attribution rule, or the shared leading-indicator judgment method, read `references/GLOSSARY.md`.

## Business Workflow Routing

| Reference | Use when the user wants to... | Example phrasings |
|---|---|---|
| `references/fm-product-scout.md` | Find products to sell, judge a product's stage, evaluate follow-selling timing, or identify blue-ocean opportunities. | "what should I sell", "is this product too late", "find growth-stage products" |
| `references/fm-creator-outreach.md` | Find creators for a product, see who is already selling a product, vet one creator, or write creator outreach copy. | "find creators", "who is selling this", "is this creator worth partnering with" |
| `references/fm-competitor-batch.md` | Compare several competitor products, shops, or creators, or explain why something suddenly became popular. | "compare these competitors", "why did this product blow up" |
| `references/fm-store-diagnosis.md` | Diagnose one shop's sales structure, product mix, traffic channels, concentration risk, or recent decline. | "analyze this shop", "why is my shop slipping" |
| `references/fm-video-brief.md` | Build a video strategy, deconstruct a viral video, write hooks, or produce a creator shooting brief. | "how should we shoot this", "deconstruct this video", "write a video brief" |

## MCP Tool Use Rules

- Use FastMoss MCP tools for live business data. Search or resolve IDs first, then call detail, trend, list, and analysis tools.
- If FastMoss MCP is missing, disabled, unauthenticated, or unreachable, state the observed reason and mark the affected FastMoss-only metrics pending. Preserve the identity and definition of metrics from other sources.
- For category work, call `search_category_by_words` before category-specific product, market, or leaderboard tools.
- For objects returned by FastMoss, prefer any returned `fastmoss_url`; otherwise call `fastmoss_detail_url_examples` and build FastMoss-site links from the returned templates.
- Treat empty tool results as "data not retrieved" rather than proof that no market activity exists; retry with another window or tool when useful.
- Respond in the user's language unless the user asks otherwise.

## Notes

- Runtime documentation lives in `references/`.
- Human-facing installation and tool-list documentation lives in `README.md` and `README.zh-CN.md`; it is not required at runtime.
