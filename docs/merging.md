# Merging pull requests

Several agents work on this repository at once, each in its own VM, and none can see the others
except through GitHub. This is how their pull requests reach `main` without one undoing another's
work or landing code that was never tested with what merged before it.

## Who merges, and when

- **Only the merge agent merges.** Every other agent finishes its work, runs the full local
  suites, pushes its branch, opens the pull request with what the checks printed, and queues it
  (below). It never runs `make land`, `gh pr merge` or anything else that merges into `main`, even
  when its pull request is green.
- **The merge agent decides the order and lands each one** with `make land PR=<n>` (it waits for
  the checks and squash-merges when they all pass, `scripts/land.sh`), when the project owner
  says so: one at a time, oldest first, each brought up to date with `main` and passing CI before
  the next starts. The exception is a pull request that fixes something failing every other
  pull request's CI (a broken test on `main`): it goes first.
- **When the project owner holds merges or pull requests,** nobody merges and nobody opens one.

## The queue

A build takes an hour or more (the full local suites, then CI), and pull requests land one at a
time. So nobody waits for a merge: queue it and go on working.

- **Queue a pull request** once its full local suites passed and it is open:
  `make queue PR=<n>`. That puts the `merge-queue` label on it and says so on it. If it is built
  on another pull request that hasn't merged yet, say which: `make queue PR=<n> STACKED_ON=<m>`.
  Queuing merges nothing.
- **The merge agent reads the queue** with `make queue-list`: the queued pull requests, oldest
  first, each with how its checks stand, whether it is up to date with `main`, and the open pull
  request it waits for, if any. It lands one only after the one it waits for.
- **Take a pull request out** by removing the label (`gh pr edit <n> --remove-label
  merge-queue`) and saying why on it.

## Working off a branch

When the next piece of work needs code that is queued but not merged yet, don't wait for it:
branch off that pull request's branch (`git switch -c <yours> origin/<theirs>`), and open your pull
request against `main` saying "Stacked on #<theirs>" at the top, and queue it with
`STACKED_ON=<theirs>`. Its diff shows the other's commits too until that one lands. Then bring
yours up to date as below: merge `main` into it, which takes the squashed commit in place of the
other's, and run the full local suites again before pushing.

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
- **Say what you did, on the pull request:** what you changed (the merge commit, a renumbered
  migration and its new number, a conflict and how it was resolved), what the full local suites
  printed, and when it will be pushed. Ask its author not to push to it meanwhile.
