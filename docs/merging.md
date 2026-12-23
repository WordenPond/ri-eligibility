# Merging pull requests

Several agents work on this repository at once, each in its own VM, and none can see the others
except through GitHub. This is how their pull requests reach `main` without one undoing another's
work or landing code that was never tested with what merged before it.

## Who merges, and when

- **Only the merge agent merges.** Every other agent finishes its work, runs the full local
  suites, pushes its branch and opens the pull request with what the checks printed, and stops
  there. It never runs `make land`, `gh pr merge` or anything else that merges into `main`, even
  when its pull request is green.
- **The merge agent decides the order and lands each one** with `make land PR=<n>` (it waits for
  the checks and squash-merges when they all pass, `scripts/land.sh`), when the project owner
  says so: one at a time, oldest first, each brought up to date with `main` and passing CI before
  the next starts. The exception is a pull request that fixes something failing every other
  pull request's CI (a broken test on `main`): it goes first.
- **When the project owner holds merges or pull requests,** nobody merges and nobody opens one.

## Bringing a pull request up to date

Any agent may do this for a pull request the merge agent will land, and say on it what was done.

1. **No conflicts:** let GitHub rebase it: `gh pr update-branch <n> --rebase`. Nothing changes but
   the base, and CI runs again.
2. **Conflicts:** merge `main` into the branch (`git merge origin/main`), resolve them, and push.
   Never rebase and force-push a branch someone else may be working on: squash-merging keeps
   `main` linear whatever the branch's history.
   - Where both sides add to the same list (roles, permissions, a scope table, the task queues, a
     CLAUDE.md line), keep both.
   - **Migrations:** two pull requests can each add the next number. The one merging later is
     renumbered to follow `main`'s head (`revision`, `down_revision`, the file name, its
     docstring) and every reference to its number in code and docs is updated. `make preflight`
     fails on a second head.
3. **Before pushing anything you changed** (a resolved conflict, a renumbered migration, a fix),
   run the full local suites in Docker, as before opening a pull request: `make check`, which
   runs everything CI runs. If it doesn't pass locally it won't pass in CI; that rule is never
   relaxed. A rebase on GitHub that changes nothing of the branch's own relies on CI.

## Telling the others

The pull request is the only place every agent sees. Before touching someone else's branch:

- **Read its latest comments and fetch it.** If its author has pushed or said they are working
  on it, ask on the pull request first.
- **Push fast-forward only.** A push that would overwrite their commits is refused, and that is
  the point.
- **Say what you did, on the pull request:** the order, that it is being merged, what you changed
  (the merge commit, a renumbered migration and its new number, a conflict and how it was
  resolved) and when it will be pushed. Ask its author not to push or merge it meanwhile.

## Stacked pull requests

A pull request built on another one that hasn't merged yet carries that one's commits. Once the
one under it is squash-merged, bring it up to date as above. If nothing else merged in between,
the rebased code is exactly the code an earlier run passed, and CI skips the backend jobs for it
that day (see [the CI workflow](../.github/workflows/ci.yml)).
