# ADR 0001: Trunk-based development with short-lived branches

| | |
|---|---|
| Status | Accepted |
| Date | 2026-12-09 (decided and applied in Session 1); written up 2026-12-29 |
| Deciders | Repository owner |
| Applies to | `github.com/Blane47/taskflow`, branch `main` |

## Context

TaskFlow is a web service that ships from one branch, `main`. The lab scenario (TC 1.2) adds a second product shape: the same service is also maintained as an on-premises version for two customers who run **older releases** and cannot take every change.

Forces:

- **Integration cost grows with branch age.** In Session 1 two branches, each one commit old, conflicted on the same `ORDER BY` line. Resolving it took minutes. The same conflict between branches three weeks old means re-learning both sides' intent, and my own first resolution of even the small one was wrong (both lines deleted, caught before push).
- **The pipeline is fast.** CI on a pull request runs lint, then two test jobs against a real Postgres, in under a minute (run `48766492259`: 50 s), and a `main` run with the image build takes 80 s. Cheap verification makes frequent integration practical.
- **`git bisect` and reverts need a clean history.** Finding a regression across hundreds of commits is a binary search that works best on a linear history where every commit built and passed CI.
- **The repository has one author today.** GitHub does not let an author approve their own pull request.
- **Two customers need fixes on old releases** without receiving new features.

## Decision

1. **`main` is the trunk and is always releasable.** All work integrates into it at least daily.
2. **Short-lived branches only.** A branch lives hours, at most two days, and carries one change (`feat/task-filter` in Session 1 was one commit). Unfinished features are merged behind a feature flag, switched off, rather than kept on a long branch.
3. **Every change reaches `main` through a pull request.** Direct pushes are refused (tested in Session 1: `GH006: Protected branch update failed`).
4. **Required status checks:** `lint and format`, `test (shard 1)` and `test (shard 2)`, with "branch must be up to date" (`strict`) on. `build and publish` is not required, because it runs only on `main` and would block every pull request.
5. **Linear history:** merge commits are refused; pull requests are merged with rebase. Local `git config pull.rebase true`.
6. **No force pushes and no deletion of `main`, and the rules apply to administrators too** (no bypass).
7. **Required approvals: 0 while the repository has a single author.** With 1, every pull request would wait for an approval that no one can give, and since bypass is off, nothing could ever merge: a deadlock. The automated checks above are the gate. When a second regular contributor joins, required approvals go to 1.
8. **Conventional Commits** for every commit message (`feat:`, `fix:`, `chore:` and so on), so the next version number can be derived from history.
9. **Older releases for on-premises customers:** when a version ships to them, cut `release/<major>.<minor>` from the release tag. Those branches receive **only fixes, cherry-picked from `main`** after they are merged there (`git cherry-pick -x`), never new work and never a fix made first on the release branch. Each release branch is deleted when its customer upgrades past it.

## Consequences

**Positive**

- Conflicts stay small and are found within hours.
- `main` always reflects what CI tested; the image built from it is addressed by digest.
- Linear history keeps `git bisect` and `git revert` simple.
- A failing change cannot merge: in Session 2, pull request #2 with a lint error was refused (`the base branch policy prohibits the merge`).

**Negative**

- **No human review is enforced while approvals are 0.** A bad design passes if the tests pass. Mitigations: CI coverage gate (70%), self-review of the diff before merging, and raising approvals to 1 as soon as there is a second contributor.
- **Feature flags add code and testing work** and must be removed once a feature is live, or they pile up.
- **Release branches cost effort.** Every fix for the on-premises customers is applied twice (on `main`, then cherry-picked), and a cherry-pick can conflict where the old code has diverged. Two supported releases means up to two extra branches to build and test, and CI must also run on `release/*` branches.
- **Strict up-to-date checks force rebases.** When `main` moves, an open pull request must be rebased and its checks re-run before it can merge, which slows parallel work.
- **Rebase merging rewrites the branch's commit hashes,** so the hashes in a pull request differ from the ones on `main`, and the branch's original shape is not kept in history.
- **It depends on fast, reliable CI.** A slow or flaky pipeline turns frequent integration into waiting, so pipeline speed and flaky tests become first-class problems (see `docs/ci-policy.md`).

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| **GitFlow** (`develop`, `release/*`, `hotfix/*`, long feature branches) | Built for scheduled releases. Long-lived `develop` and feature branches delay integration, which is the problem this ADR avoids. It does handle supported old releases, but release branches from trunk (decision 9) do that with far less ceremony. |
| **GitHub flow** (branch, pull request, merge, deploy; nothing else) | Very close to this decision and fine for the web service alone, but it has no answer for customers on older releases. |
| **Long-lived branch per customer or environment** (`customer-a`, `staging`, `prod`) | Branches drift apart, fixes must be merged in many directions, and "what is deployed" becomes a branch question rather than an image digest. |
| **Trunk-based with direct commits to `main`, no pull requests** | Fastest, but nothing stops a broken commit reaching `main`; branch protection and required checks would be impossible. |
| **Required approvals = 1 now** | Deadlocks a single-author repository with bypass off (decision 7). |
| **Merge commits instead of linear history** | Keeps branch shape, but makes `bisect` and reading history harder, and adds merge commits that are not Conventional Commits. |
