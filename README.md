# holo-templates

Community templates for [holo](https://github.com/l3uddz/holo). A template
asks a few questions and creates the Compose file of an app for you.

holo reads this repository by default. It needs holo v0.25.0 or later.

```sh
holo docker templates                          # list the templates
holo docker new media/plex --template plex     # create a service from one
holo docker configure media/plex               # change your answers later
holo update                                    # get new versions of the file
```

Read the file that holo creates before you run `holo docker up`. The comments
at its top hold the next steps.

## Templates

| Name | App |
| --- | --- |
| [`plex`](plex/compose.yml) | Plex Media Server, on your LAN or through Caddy with HTTPS |

Plex blocks servers at the hosting provider Hetzner. A server there can be
claimed, but Plex refuses to register it, so it does not show up in your apps.
A Plex employee [confirmed this](https://forums.plex.tv/t/cant-publish-to-plex-tv/946849)
in December 2026.

## Change a template or add one

Each top-level folder with a `template.toml` and a `compose.yml` is a
template. [Community templates](https://github.com/l3uddz/holo/blob/main/docs/templates.md#write-a-template)
in the holo docs describes both files.

Check your change before you open a pull request. This starts no container:

```sh
holo docker templates check .
```

## Publish a release

holo reads only the latest release, so a merge alone changes nothing for users.
After the pull request merges, tag that commit on `main` with the next version:

```sh
git switch main && git pull
git tag v1.2.0
git push origin v1.2.0
```

- Raise the last number for a fix, such as `v1.1.2`.
- Raise the middle number for a new template or a new question.
- Raise the first number for a change that needs action from users, or that adds
  another service to a template. Say so in the release notes.

[release.yml](.github/workflows/release.yml) makes sure that the tag is on
`main`, checks the templates, and publishes the archive and `SHA256SUMS` as a
GitHub Release. `holo update` then offers the change to every user, so a change
must keep existing services working. Give each new question a `default`.

## License

Licensed under either of [Apache License, Version 2.0](LICENSE-APACHE) or
[MIT license](LICENSE-MIT) at your option.
