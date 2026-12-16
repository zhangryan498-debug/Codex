# Stage A archive-location proof for EXT-NOV-53BDF3A

The December 10, 2026 checks located the original November archive commit and the checkout paths named in Slice 222. This closes the archive-location portion of the gap for Track B review.

## Git evidence

| Evidence | Verified value |
| --- | --- |
| Original archive commit, dated November 7, 2026 | `53bdf3aa782579ba087cd883af7cf5eaf182bd2f` |
| Original commit tree | `783187e88dff32586c1007c9f3a536878caa33b3` |
| Filtered history mapping, verified against the local `archive/history-filtered` tag | `e0f62d240bb9a614c9e106496b45761f3dc6eb11` |

A recursive Git tree listing returned these paths relative to the original archive root. A filesystem existence check found all 144 listed files in the archive checkout.

| Path family in the pinned tree | Files |
| --- | ---: |
| `runtime-agents/` | 46 |
| `skills/*/SKILL.md` | 20 |
| `data-pipeline/snapshots/` | 51 |
| `docs/roadmap.md` | 1 |
| `docs/superpowers/` | 2 |
| `research/jd/` | 24 |

## Locations found in the archive checkout

The pinned tree returned zero entries for the following checkout-only path families.

| Path family | Filesystem result |
| --- | --- |
| `data-pipeline/data/` | Raw samples were located in `_raw/2026-11-06/`, `_raw/probe/`, and `tiktok/_raw/fetch_hot_selling_products_list_*.json` under this directory. The literal `data-pipeline/raw/` directory was absent in the archive checkout. |
| `docs/reports/calc-*` and `docs/reports/render-*` | 42 and 12 direct files, respectively. |
| `docs/provider-evidence/` | The saved receipt recorded 2,331 entries. The December 10 recheck enumerated 1,168 files and 77 directories. The reason for the discrepancy remains unverified. |
| `work/compound-ledger-v3-20261111/*/*/downstream-expired.json` | Six exports, with four under `cn-receivers-first/` and two under `ph-receivers-first/`. |

## Sources and verification boundary

- `work/2026-12-10/stage-a-external/locate-receipt.md`, EXT-NOV-53BDF3A row and November archive locations, checked December 10, 2026, from 07:05 to 07:09 Mountain time.
- `work/role1-deep-codebase-review-2026-12-06.md`, Slice 222, line 21976.
- [`docs/ARCHIVE-SCOPE.md`](../ARCHIVE-SCOPE.md#已纳入), original-to-filtered commit map.

Git metadata verifies the original commit, its tree, and the filtered reference. Filesystem enumeration verifies the locations and counts observed in the checkout. Checkout-only file bytes and private originals remain unverified. The raw samples, report scripts, provider bundles, and downstream exports remain in the archive.
