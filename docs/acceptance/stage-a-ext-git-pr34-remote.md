# Stage A evidence for the PR #34 merge

The December 10, 2026 Stage A location receipt and the local Git checks below supply the evidence for closing Slice 222 gap `EXT-GIT-PR34-REMOTE`. GitHub records [PR #34](https://github.com/zhangryan498-debug/Codex/pull/34) as merged into `dt-project`, with the reviewed head and merge commit listed below.

| Git object | SHA |
| --- | --- |
| Reviewed commit | `7bb6104d63f7396316b0d651318fa12b0c3f4748` |
| PR #34 merge commit | `b9ca8d2a5aea1393e2fab18c58807fda26bda79f` |
| Tree shared by both commits | `c5886bbeff51a0e9602b85b9c8b52eeea5ba80a2` |

## November 26, 2026 migration baseline

On November 26, 2026, the local migration record at `d6e98ca9fa38b724d28984614b44f81618b4cdd6:docs/ARCHIVE-SCOPE.md:28` stated: ‘没有配置 Git 远程仓库。’ A December 11, 2026 `git remote -v` check in the current D&T checkout listed `origin` for fetch and push.

## Dated remote evidence

The Stage A location receipt, row `EXT-GIT-PR34-REMOTE`, records these commands from December 10, 2026, 07:05–07:09 Mountain time (UTC−07:00).

```text
git ls-remote --heads origin refs/heads/dt-project refs/heads/main
git fetch --no-write-fetch-head --refmap= --no-tags --no-recurse-submodules --no-auto-maintenance origin refs/heads/dt-project refs/heads/main
```

Both commands exited 0. The first returned these branch tips during that interval.

```text
b9ca8d2a5aea1393e2fab18c58807fda26bda79f    refs/heads/dt-project
98663d83b1490affc909ae17dd9e341c1f23400e    refs/heads/main
```

The receipt records that the merge object was available locally before and after the fetch. The observed `dt-project` tip was the PR #34 merge itself. The `main` value documents the remote state at the time of the receipt.

## Local object verification

Run from the D&T repository.

```text
git cat-file -t 7bb6104d63f7396316b0d651318fa12b0c3f4748
git cat-file -t b9ca8d2a5aea1393e2fab18c58807fda26bda79f
git rev-parse '7bb6104d63f7396316b0d651318fa12b0c3f4748^{tree}' 'b9ca8d2a5aea1393e2fab18c58807fda26bda79f^{tree}'
git diff --exit-code '7bb6104d63f7396316b0d651318fa12b0c3f4748^{tree}' 'b9ca8d2a5aea1393e2fab18c58807fda26bda79f^{tree}' --
```

All four commands exited 0. Each object type was `commit`. The tree lookup printed `c5886bbeff51a0e9602b85b9c8b52eeea5ba80a2` twice, and the tree diff was empty. The complete tracked file tree of the reviewed commit is therefore identical to the one in the PR #34 merge observed on `dt-project`.
