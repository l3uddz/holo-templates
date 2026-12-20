# Create or change a template

This page takes you from an app to a checked template. The holo docs define the
format, and this page links to the part that each step needs. Use
[`plex`](plex/) as a worked example.

## The format

Read [Write a template](https://github.com/l3uddz/holo/blob/main/docs/templates.md#write-a-template)
before you write one. To read it in a terminal:

```sh
curl -fsSL https://raw.githubusercontent.com/l3uddz/holo/main/docs/templates.md
```

| To find | Read |
| --- | --- |
| The types of question, `default`, `when` and secrets | [The questions: `template.toml`](https://github.com/l3uddz/holo/blob/main/docs/templates.md#the-questions-templatetoml) |
| How `[[ ]]` fills in an answer and `[% %]` chooses lines | [The Compose file: `compose.yml`](https://github.com/l3uddz/holo/blob/main/docs/templates.md#the-compose-file-composeyml) |
| The `HOLO_*` variables, such as `HOLO_DATA_DIR` | [Preferences](https://github.com/l3uddz/holo/blob/main/docs/configuration.md#preferences) |
| The labels that give a service a web address | [Ask for a route](https://github.com/l3uddz/holo/blob/main/docs/routes.md#ask-for-a-route) |
| The labels that keep files out of a backup | [Backup rules](https://github.com/l3uddz/holo/blob/main/docs/backup.md#backup-rules) |
| What holo warns about in a service | [Conventions that holo checks](https://github.com/l3uddz/holo/blob/main/docs/services.md#conventions-that-holo-checks) |

## Steps

1. Read the docs of the app's image. Find its ports, the folders that hold
   data, the user it runs as, its healthcheck, and the settings it needs.
   Do not guess any of these.
2. Create a folder with the name of the template, and write `compose.yml` for
   the most common setup.
3. Decide what to ask. Ask only what differs between hosts and changes the
   file. If a `HOLO_*` variable holds the value, use the variable. A user can
   change anything else in `compose.local.yml`.
4. Write `template.toml`, and put the answers into `compose.yml`.
5. Start `compose.yml` with a comment that lists what the user does before the
   first `holo docker up`, and after it.
6. Add the template to the table in [README.md](README.md#templates).
7. If the template asks a question without a default, or mounts a host folder
   outside `HOLO_DATA_DIR`, add its smoke-test answers in
   `.github/smoke/<template>.toml` (see [Smoke test](#smoke-test)).
8. [Check it](#check), and [look at the result](#look-at-the-result).

## Rules

`holo update` rewrites the files that a template made, on every host. So a
change to a published template must keep existing services working:

- Keep their data, their `compose.local.yml` overrides and the names that other
  services use.
- Give each new question a `default` that does not change what an existing
  service does.
- Do not rename a question or remove a choice without a strong reason. Each
  user must then run `holo docker configure`.

For every template:

- Add a `healthcheck` that works in the image, and allow enough time for a slow
  first start. [autoheal](https://github.com/l3uddz/holo/blob/main/docs/autoheal.md)
  restarts a service whose check fails. Check it again when you change the
  image.
- Say in a comment why a service needs unusual access or turns off a check of
  holo.
- If it needs a new feature of holo, release holo first. Then raise
  `HOLO_VERSION` in [ci.yml](.github/workflows/ci.yml) and
  [smoke.yml](.github/workflows/smoke.yml), and the version in `README.md`.
- This repository is public. Never commit hostnames, IP addresses, domains,
  tokens or other details of a real deployment. Use `example.com` and
  `192.0.2.0/24`.

## Check

```sh
holo docker templates check .
```

This fills in every combination of answers and checks each file with Compose.
It needs `docker compose` and the holo release in `HOLO_VERSION` or later. It
starts no container, so it cannot tell you that the app works.

### Smoke test

CI also boots each changed template in Docker and waits until its `healthcheck`
reports `healthy` (and runs every template on release tags and weekly). To run
the same test locally:

```sh
python3 .github/scripts/smoke.py run <template>
```

The runner renders `compose.yml` with `holo docker templates render` (needs the
holo release in `HOLO_VERSION` or later), sets `HOLO_LAN_IP=127.0.0.1`, a
temporary `HOLO_DATA_DIR`, your UID/GID, the GID of `/var/run/docker.sock`, and
`UTC`, then pulls, starts, waits for `healthy`, and tears down with
`docker compose down -v`.

If your template has a question without a default (such as `expose`) or mounts
a host folder outside `HOLO_DATA_DIR`, put its flat top-level answers in
`.github/smoke/<template>.toml` (never in a top-level folder, which would enter
`holo-templates.tar.gz`):

```toml
expose = "lan"
media = "${SMOKE_TMP_DIR}/media"
```

Use `${SMOKE_TMP_DIR}` for temporary folders that the runner expands and cleans
up. If a template also needs extra environment variables, a longer health
timeout or files in its data folder during smoke tests, keep those runner-only
settings separate in `.github/smoke/<template>.smoke.toml` (with `[env]`,
`timeout_seconds` and/or `[files]`), which is never passed to `holo`. Each key in
`[files]` is a path in `HOLO_DATA_DIR/<service>`, and its value is the content.

## Look at the result

`holo docker new` reads only published releases. To see the file that a user
gets before you open a pull request,
[publish a release](https://github.com/l3uddz/holo/blob/main/docs/templates.md#publish-templates)
in a fork. Then create a service from it with a separate holo configuration.
This starts no container:

```sh
export HOLO_CONFIG="$(mktemp -d)/config.toml" HOLO_STACKS_DIR="$(mktemp -d)"
export HOLO_TEMPLATE_REPOS=<you>/holo-templates
holo stack new preview
holo docker new preview/<name> --template <template>
```

Read the file and the access that holo lists. Run `holo docker up` only on a
host that has no real services.
