# Agent guide

Community templates for [holo](https://github.com/l3uddz/holo). holo reads the
latest release of this repository on every host that uses the default
preferences. This repository holds no holo code.

## Layout

- `<template>/`: one template, with its questions in `template.toml` and its
  Compose file in `compose.yml`. Every top-level folder that is not hidden goes
  into the release archive, so add such a folder only for a template.
- `.github/workflows/ci.yml`: checks the templates with a released holo.
- `.github/workflows/release.yml`: checks and publishes a tag.

[Write a template](https://github.com/l3uddz/holo/blob/main/docs/templates.md#write-a-template)
in the holo docs is the reference for the format. Do not repeat it here.

## Rules for templates

`holo update` rewrites the files that a template made, on every host.

- A change must keep existing services working: their data, their
  `compose.local.yml` overrides and the names other services use.
- Give each new question a `default` that does not change what an existing
  service does. Do not rename a question or remove a choice without a strong
  reason: each user must then run `holo docker configure`.
- A secret is a `variable` question with `secret = true`, or a `${NAME}` that
  the user sets with `holo env`. Never write one into the file.
- No template is an ingress controller or holds the label
  `holo.ingress.controller`. Those belong in holo.
- If you change an image, check that the healthcheck still works in it.
  autoheal restarts a service whose check fails.
- If a template needs a new holo feature, release holo first. Then raise
  `HOLO_VERSION` in `ci.yml` and the version in `README.md`.
- Add each new template to the table in `README.md`.

This repository is public. Never commit hostnames, IP addresses, domains,
tokens or other details of a real deployment. Use `example.com` and
`192.0.2.0/24`.

## Check

```sh
holo docker templates check .
```

It needs the holo release in `HOLO_VERSION` or later, and `docker compose`. It
starts no container. To see the file that a user gets, use `holo docker new`
in a test stack. Never deploy a test to a host with real services.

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
