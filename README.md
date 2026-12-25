# holo-templates

Community templates for [holo](https://github.com/l3uddz/holo). A template
asks a few questions and creates the Compose file of an app for you.

holo reads this repository by default. It needs holo v0.28.0 or later.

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
| [`autoscan`](autoscan/compose.yml) | Autoscan, for services in the same stack, on your LAN, through a Cloudflare tunnel, or through Caddy with HTTPS |
| [`plex`](plex/compose.yml) | Plex Media Server, on your LAN or through Caddy with HTTPS |
| [`portainer`](portainer/compose.yml) | Portainer, on your LAN, through a Cloudflare tunnel, or through Caddy with HTTPS |
| [`silo`](silo/compose.yml) | Silo Media Server on your LAN or through Caddy, with optional direct UDP connections, Meilisearch and a separate address for Jellyfin apps |
| [`tautulli`](tautulli/compose.yml) | Tautulli, on your LAN, through a Cloudflare tunnel, or through Caddy with HTTPS |

Plex blocks servers at the hosting provider Hetzner. A server there can be
claimed, but Plex refuses to register it, so it does not show up in your apps.
A Plex employee [confirmed this](https://forums.plex.tv/t/cant-publish-to-plex-tv/946849)
in December 2026.

### Jellyfin apps with Silo

Choose **Enable Jellyfin app support in Silo?** to give apps their own
address. The default is off. If you already opened port 8096 with this
template, your existing answer keeps it on the LAN.

| Access | Address for a service named `silo` | What to set up |
| --- | --- | --- |
| LAN (default when enabled) | `http://<lan_ip>:8096` | Set `lan_ip` to a private address. |
| Caddy | `https://silo-jf.<public_domain>` | Set up Caddy and DNS for the second hostname. |
| Tunnel | `https://silo-jf.<public_domain>` | Set up Dockflare and Cloudflare Tunnel. The public route skips the Access login. Check that your plan allows streaming. |
| Direct | `http://<public_ip>:8096` | The host must own `public_ip`. This exposes unencrypted HTTP. Prefer Caddy for internet access. |

Caddy and Tunnel use a small TCP forwarder called `<name>-jf` to reach
Silo's port 8096. Keep that service name free. Silo sets the Jellyfin
address and enables the listener when the container starts. The Jellyfin
web player is optional.

Turning the template option off removes the route. Silo remembers settings
from the environment. To turn off the listener inside the stack too, open
**Admin > Integrations > Compatibility > Jellyfin**, turn off **Allow
Jellyfin apps to connect**, save and restart Silo.

### Database memory with Silo

Silo sizes its PostgreSQL from the memory of the host, but stops at a cache
of 512 MB. That suits most libraries. If the database has grown to several
GB and the host has memory to spare, choose a larger amount for **How much
memory should Silo plan for PostgreSQL?**. To see the size of the database:

```sh
docker exec -u silo silo psql -h /run/postgresql -d silo -c "SELECT pg_size_pretty(pg_database_size('silo'))"
```

Choose less than the host has free. PostgreSQL keeps the cache for itself,
and queries can use more on top. To go back, choose **Automatic**.

After a change on an existing server, run `holo docker up`, wait until Silo
is healthy, and then run `holo docker restart <name>`. Silo saves the new
cache size at the first start, and PostgreSQL uses it from the second. Both
steps interrupt playback and running tasks. To check the result:

```sh
docker exec -u silo silo psql -h /run/postgresql -d silo -c "SHOW shared_buffers"
```

### Direct connections with Silo

When Silo is exposed through Caddy, choose **Open a UDP port for direct
connections from native Silo apps?** to publish a UDP port straight to the
Silo container (default `8094`). The default is off so existing services do
not open a new port on `holo update`.

Sign-in, API calls and signaling (`/api/v2/direct-connections/signal` over
WebSocket) stay on Caddy HTTPS. Only native Silo app media streams use the
UDP port; Jellyfin-compatible apps do not. Host and container ports must
match because Silo advertises the port it binds, so choosing another port
sets both `SILO_NET_DIRECT_UDP_PORT` and the mapping. See
[Silo's Docker reference](https://siloserver.org/docs/docker#direct-connection-port)
for the optional `SILO_NET_DIRECT_*` tuning variables.

Allow inbound UDP on that port in any cloud firewall or router port
forward, and do not proxy it through Caddy. Behind carrier-grade NAT, IPv4
port forwarding is not possible and direct connections rely on hole
punching. If UDP fails, apps fall back to Caddy HTTPS.

After starting or reconfiguring Silo, open **Admin > Server > Network
Access**, confirm **Enable direct connections** is on, select **Run check**
and review **NAT mapping**. Turning the template option off removes the
host UDP port; to stop the listener inside Silo too (on by default in
current builds), turn **Enable direct connections** off on that same page.

## Change a template or add one

[CONTRIBUTING.md](CONTRIBUTING.md) has the steps, the rules and the check.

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
`main`, checks and smoke-tests the templates, and publishes the archive and
`SHA256SUMS` as a GitHub Release. `holo update` then offers the change to every
user.

## License

Licensed under either of [Apache License, Version 2.0](LICENSE-APACHE) or
[MIT license](LICENSE-MIT) at your option.
