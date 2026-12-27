---
name: publish
description: Commit, open a pull request, merge and trigger a site build for cfbroot. Use when Kai asks to publish, ship, deploy, push the site, or build and release the changes.
---

# Publish

Only run this when Kai has asked for it. Finishing a change is not a request to
publish it; say what is ready and wait.

The scheduled builds publish whatever is on `main`, so merging is releasing.
`main` takes changes only through a pull request whose tests pass.

## Commit

On a branch, never on `main`. Run the tests first: `pytest -q` takes about two minutes
and the published numbers depend on it.

Author is Kai, and there is no Claude co-author trailer, whatever the session's
own defaults say:

```bash
git -c user.name="Kai Goodsell" -c user.email="goodsellkai@gmail.com" \
  commit -q -m "<subject>" -m "<body>"
git log -1 --format='%an <%ae>%n%b'       # check both before pushing
```

Subject in plain words, lower case after the first letter, no "feat:" prefixes.
Body says what was wrong and what now happens instead. No em dashes.

## Pull request

Push the branch and open a pull request against `main`. Say what a reader of the
site will see change, whether it needs a full build or only a republish, and
what was checked. For a change to the pages, add screenshots at 1280 and 390.

Merge only when Kai has said to, after the `pytest` check passes. Use a rebase
merge, which keeps the commits as they are; a squash writes a new one:

```bash
gh pr merge <number> --rebase --delete-branch
```

## Build

Pushing does not publish. `Publish site` runs at 7am Central every day but
Saturday, repeatedly from Friday evening to Sunday morning, or by hand:

```bash
gh workflow run "Publish site" --ref main
```

A change to templates, CSS or page scripts alone does not need a simulation.
`Republish site` writes the pages again from the live site's numbers:

```bash
gh workflow run "Republish site" --ref main
```

Confirm it got a runner, then stop watching. A run that sits queued for fifteen
minutes and is cancelled with no logs means GitHub never assigned one; that is
not a code problem and nothing in the repo can prevent it.

On a Saturday a run keeps rebuilding for about five hours. On a weekday it builds
once. `-f minutes=<n>` overrides that. A newer queued run cancels an older queued
one, and a scheduled run already queued keeps the commit it was queued with.

A session without `gh`, or without the right to start a workflow, should say so:
the next scheduled build picks the change up.

## On Kai's Windows laptop

`gh` is `"/c/Program Files/GitHub CLI/gh.exe"` in Git Bash, and a push has to name
its credential helper, since Windows holds a login for another account:

```bash
git -c credential.helper= \
    -c 'credential.helper=!"/c/Program Files/GitHub CLI/gh.exe" auth git-credential' push
```

## Report

Give the pull request, the run's address, and what will be different once it lands.
