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
| [`home-assistant`](home-assistant/compose.yml) | Home Assistant, on your LAN, and also through a Cloudflare tunnel or through Caddy with HTTPS |
| [`plex`](plex/compose.yml) | Plex Media Server, on your LAN or through Caddy with HTTPS |
| [`portainer`](portainer/compose.yml) | Portainer, on your LAN, through a Cloudflare tunnel, or through Caddy with HTTPS |
| [`silo`](silo/compose.yml) | Silo Media Server on your LAN or through Caddy, with optional direct UDP connections, Meilisearch and a separate address for Jellyfin apps |
| [`tautulli`](tautulli/compose.yml) | Tautulli, on your LAN, through a Cloudflare tunnel, or through Caddy with HTTPS |

Plex blocks servers at the hosting provider Hetzner. A server there can be
claimed, but Plex refuses to register it, so it does not show up in your apps.
A Plex employee [confirmed this](https://forums.plex.tv/t/cant-publish-to-plex-tv/946849)
in December 2026.

### Home Assistant with AI apps

Home Assistant has an MCP server, so an AI app can control your devices. Give
the app its own user, and let it see only what it needs:

1. In **Settings > System > AI**, enable **Model Context Protocol**.
2. In **Settings > People > Users**, add a user for the app. Do not make it an
   administrator, and leave **Local access only** off. Home Assistant does not
   count Tailscale addresses as local.
3. Log in as that user. In its profile, under **Security**, create a
   long-lived access token.
4. In **Settings > Voice assistants > Expose**, choose what the app can use.
   Home Assistant exposes media players, lights and more by default, but no
   scripts.
5. Give the app one of the addresses below, and the HTTP header
   `Authorization: Bearer <token>`.

Use `/api/mcp/assist`. It offers only the entities that you expose. The main
address `/api/mcp` offers every tool by default, needs an administrator, and
can change Home Assistant itself.

| The app runs | `expose` | Address for a service named `home-assistant` |
| --- | --- | --- |
| On your LAN | any | `http://<lan_ip>:8123/api/mcp/assist` |
| On your tailnet, such as Grok Bot or Muse with their Tailscale connectors | any | `http://<host>.<tailnet>.ts.net:8123/api/mcp/assist` |
| In the cloud, and can send a header | `caddy` or `tunnel_public` | `https://home-assistant.<public_domain>/api/mcp/assist` |
| In the cloud, and signs in with OAuth | `tunnel_private` | The address of [your portal](#one-sign-in-for-ai-apps-in-the-cloud) |

- For the tailnet address, Tailscale must run on the host itself. Tailscale
  encrypts the connection, so it needs no HTTPS. If you use `tailscale serve`
  instead, add `127.0.0.1` to **Trusted proxies** in Home Assistant.
- `caddy` and `tunnel_public` also put the login page of Home Assistant on the
  internet. Use strong passwords, and turn on multi-factor authentication for
  each administrator.
- `tunnel_private` puts a Cloudflare Access login in front of every address,
  also the MCP server. Your LAN and tailnet still reach port 8123 without that
  login. An app in the cloud needs a portal.

#### One sign-in for AI apps in the cloud

Apps such as ChatGPT, Claude, Gemini, Grok and Muse add an MCP server by its
address, and sign in with OAuth. A [Cloudflare MCP server portal][portal] gives
them one address for all your MCP servers, behind the same login as your
private routes. The apps never get the token of Home Assistant, because the
portal adds it. You need `tunnel_private`.

1. In Cloudflare Zero Trust, create an Access
   [service token][service-token] for the portal.
2. Add a self-hosted Access application for
   `home-assistant.<public_domain>` with the path `api/mcp`. Give it one
   policy, with the action **Service Auth**, that admits only that service
   token. Access uses the most specific path, so the rest of Home Assistant
   keeps the login that Dockflare manages.
3. In **Access controls > MCP Portals**, add an MCP server with the address
   `https://home-assistant.<public_domain>/api/mcp/assist`. Add an Allow
   policy for yourself. Choose authentication with
   [custom headers][portal-headers], and set these three:
   - `CF-Access-Client-Id` and `CF-Access-Client-Secret`, from step 1
   - `Authorization`, with the value `Bearer <token>`
4. Add a portal with that server, and an Allow policy that admits only you.
   Everyone that this policy admits can control your home.
5. In the advanced settings of the portal, make sure that **Managed OAuth** is
   on. Add the callback of each app that you use to **Allowed redirect URIs**:

   | App | Callback |
   | --- | --- |
   | ChatGPT | `https://chatgpt.com/connector_platform_oauth_redirect` |
   | Claude | `https://claude.ai/api/mcp/auth_callback` |
   | Gemini | The six addresses in [Google's guide][gemini-oauth] |
   | Grok | `https://grok.com/connectors-oauth-exchange-code/` |
   | Grok Bot | `https://www.cursor.com/agents/mcp/oauth/callback`, `https://www.cursor.com/bot/mcp/oauth/callback` and `cursor://anysphere.cursor-mcp/oauth/callback` |
   | Muse | `https://muse.ai/api/hatch/oauth/callback` and `https://agent.meta.ai/api/hatch/oauth/callback` |

   Apps change these addresses. If a sign-in fails, compare the `redirect_uri`
   in the address bar with this list.
6. Give each app the address `https://<portal>/mcp`. In Muse, ask for it in a
   chat, and tell Muse to use its built-in connector feature with OAuth.

For another MCP server, repeat steps 2 to 4 and add it to the same portal. The
apps keep their address and their sign-in. Do not turn on **Managed OAuth** on
an application that Dockflare created. Dockflare replaces the settings of that
application when it updates it.

[portal]: https://developers.cloudflare.com/cloudflare-one/access-controls/ai-controls/mcp-portals/
[portal-headers]: https://developers.cloudflare.com/cloudflare-one/access-controls/ai-controls/mcp-portals/#bearer-authentication-credentials
[service-token]: https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/
[gemini-oauth]: https://developers.google.com/connected-apps/mcp/oauth

#### Switch inputs and open apps

`/api/mcp/assist` can turn a TV on or off, and change its volume and playback.
It has no tool to choose an input or open an app. Add two scripts for that, and
expose both. Each exposed script becomes a tool, and its fields become the
options of that tool. So the app can combine them: "switch the bedroom TV to
the Shield, and open Silo on it".

Home Assistant does not tell the app which inputs and apps exist. So list yours
in the `options`. Create each script in **Settings > Automations & scenes >
Scripts**, choose **Edit in YAML**, and change the names.

```yaml
alias: Switch TV input
description: Turns on a TV and switches it to the input of a connected device.
fields:
  tv:
    name: The TV
    required: true
    selector:
      select:
        options: [Bedroom TV, Living room TV]
  input:
    name: The device to show on the TV
    required: true
    selector:
      select:
        options: [Shield, Apple TV]
variables:
  tvs:
    Bedroom TV:
      entity: media_player.bedroom_tv
      inputs: { Shield: HDMI 1 }
    Living room TV:
      entity: media_player.living_room_tv
      inputs: { Shield: HDMI 1, Apple TV: HDMI 2 }
sequence:
  - if: "{{ input not in tvs[tv].inputs }}"
    then:
      - variables:
          result: { error: "{{ input }} is not connected to {{ tv }}" }
      - stop: The input does not exist
        response_variable: result
  - if: "{{ states(tvs[tv].entity) in ['off', 'standby'] }}"
    then:
      - action: media_player.turn_on
        target:
          entity_id: "{{ tvs[tv].entity }}"
      - wait_template: "{{ states(tvs[tv].entity) not in ['off', 'standby', 'unavailable'] }}"
        timeout: "00:00:30"
      - if: "{{ not wait.completed }}"
        then:
          - variables:
              result: { error: "{{ tv }} did not turn on" }
          - stop: The TV did not turn on
            response_variable: result
  - action: media_player.select_source
    target:
      entity_id: "{{ tvs[tv].entity }}"
    data:
      source: "{{ tvs[tv].inputs[input] }}"
```

```yaml
alias: Open app
description: Opens an app on a TV or a streaming device.
fields:
  device:
    name: The TV or streaming device
    required: true
    selector:
      select:
        options: [Bedroom Shield, Living room Apple TV]
  app:
    name: The app
    required: true
    selector:
      select:
        options: [Silo, YouTube]
variables:
  devices:
    Bedroom Shield: remote.bedroom_shield
    Living room Apple TV: media_player.living_room_apple_tv
sequence:
  - if: "{{ devices[device].startswith('remote.') }}"
    then:
      - action: remote.turn_on
        target:
          entity_id: "{{ devices[device] }}"
        data:
          activity: "{{ app }}"
    else:
      - action: media_player.select_source
        target:
          entity_id: "{{ devices[device] }}"
        data:
          source: "{{ app }}"
```

- The `source_list` attribute of a media player holds the exact names of its
  inputs and apps. Use those names. LG, Samsung, Roku and Apple TV list their
  apps there.
- For Android TV, such as a Shield, use the `remote` entity of the **Android TV
  Remote** integration. In the options of that integration, add each app with
  its package name and the name that you use in the script. To find the package
  name, open the app, and read the `current_activity` attribute of the remote.
- An LG TV turns on only after you add an automation: the trigger **TV turn on
  requested**, with the action **Send magic packet** of the **Wake on LAN**
  integration. Allow Wake-on-LAN in the settings of the TV too.

#### Devices that Home Assistant does not find

Discovery and Wake-on-LAN reach only the network of the host. For a device on
another VLAN, add its integration by IP address, and set `broadcast_address`
in **Send magic packet**. Your router must allow both.

### Silo versions and updates

Since version 0.24.0, Silo has releases. The answer to **Which Silo image
tag?** decides what `holo docker up` pulls:

| Tag | What you get |
| --- | --- |
| `latest` (default) | The newest release. Before 0.24.0, this was every build. |
| `dev` | Every build. |
| `0.24` | The newest release of the 0.24 line. |
| `0.24.1` or `build-4039` | Only that release or build. |

To change the tag, run `holo docker configure <name> --set tag=dev`, and then
`holo docker up`.

Silo cannot downgrade its database, so prepare each upgrade:

1. Read the [release notes](https://github.com/Silo-Server/silo-server/releases).
2. Record the tag of the image that runs now:

   ```sh
   docker inspect --format '{{index .Config.Labels "org.opencontainers.image.version"}}' <name>
   ```

3. Run `holo backup create <name>`. To go back later, set the recorded tag and
   restore this backup.

Silo also copies its database before it changes the format, and does not start
if that copy fails. Leave free space for it in the data folder.

To go from `dev` or a `build-N` tag to `latest`, wait for a release that
includes your build. Silo does not stop you from starting an older image on a
newer database, and parts of it can then fail. Silo's docs show
[how to check](https://siloserver.org/docs/updates#switch-between-releases-and-dev-builds).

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
and review **NAT mapping**.

Silo turns on direct connections by default, also on your LAN and without the
template option. It then asks the STUN servers of Cloudflare and Google for
the public address of the host, and gives that address to the apps of
signed-in users. The template option controls only the host UDP port. If a
proxy or tunnel must hide the address, turn **Enable direct connections** off
on that same page.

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
