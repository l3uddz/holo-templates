# Agent guide

Community templates for [holo](https://github.com/l3uddz/holo). holo reads the
latest release of this repository on every host that uses the default
preferences. This repository holds no holo code.

## Layout

- `<template>/`: one template, with its questions in `template.toml` and its
  Compose file in `compose.yml`. Every top-level folder that is not hidden goes
  into the release archive, so add such a folder only for a template.
- `CONTRIBUTING.md`: how to create, change and check a template.
- `.github/workflows/ci.yml`: checks the templates with a released holo.
- `.github/workflows/release.yml`: checks and publishes a tag.

## Templates

Before you create or change a template, read [CONTRIBUTING.md](CONTRIBUTING.md)
and the parts of the holo docs that it links to. holo defines the format, so do
not write the syntax from memory and do not copy it into this repository. If
the holo docs miss something, fix them there.

Run `holo docker templates check .` before you push. Never publish a release in
a fork, or deploy a template, unless the user asks.

## Delivery

- Never commit to `main`. Start a branch `<type>/<slug>` from `main` and open a
  pull request. A ruleset requires the pull request, the CI job `check` and a
  merge commit. GitHub deletes the branch after the merge.
- Commit subjects and PR titles use `<type>(<scope>)[!]: <summary>`, with at
  most 72 characters. The scope is the template, such as `plex`, or `ci`,
  `readme` or `agents`.
- The maintainer merges pull requests. Do not merge one yourself.
- A merge publishes nothing. Follow
  [Publish a release](README.md#publish-a-release), and push a tag only when
  the maintainer asks for a release.
