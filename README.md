# holo-templates

Community templates for [holo](https://github.com/l3uddz/holo). A template
asks a few questions and creates the Compose file of an app for you.

holo reads this repository by default. It needs a holo release after v0.24.1.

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

## Change a template or add one

Each top-level folder with a `template.toml` and a `compose.yml` is a
template. [Community templates](https://github.com/l3uddz/holo/blob/main/docs/templates.md#write-a-template)
in the holo docs describes both files.

Check your change before you open a pull request. This starts no container:

```sh
holo docker templates check .
```

## Publish a release

holo reads only the latest release. Push a tag `vMAJOR.MINOR.PATCH` from
`main`, and the workflow checks the templates and publishes them. `holo
update` then offers the change to every user, so a change must keep existing
services working. Give each new question a `default`.

## License

Licensed under either of [Apache License, Version 2.0](LICENSE-APACHE) or
[MIT license](LICENSE-MIT) at your option.
