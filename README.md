# WiZ Panel – Local Web Controller for Philips WiZ Smart Lights

WiZ Panel is a self-hosted, browser-based controller for Philips WiZ smart lights, plugs, and fixtures on your local network. Discover your lights, adjust an entire room from one screen, and save your favorite lighting setups as presets. It runs in Docker or directly with Python, talks to your lights over the LAN using the WiZ local UDP protocol, and needs no cloud account or phone app to control lights that are already set up.

**Keywords:** WiZ, WiZ Connected, Philips WiZ, Philips Smart LED, Signify, smart bulb, smart light, smart plug, local control, LAN control, UDP, home automation, self-hosted, web UI, dashboard, Docker, FastAPI, Python, RGB, tunable white, color temperature, dimmer, rooms, scenes, presets, timers.

> [!IMPORTANT]
> **WiZ Panel only controls lights that are already set up and connected to your Wi-Fi.**
> - It does **not** add, pair, or configure new lights. Use the official WiZ app to connect new lights to your network first.
> - It does **not** update or upgrade light firmware. Use the official WiZ app for firmware updates.
> - It works only with lights on the **same local network** as the computer running WiZ Panel. It does not use the WiZ cloud and cannot control lights remotely over the internet.

## Features

- **Devices** lets you discover lights, rename them, toggle their power, and see their reported lighting settings.
- **Rooms** groups lights using the room IDs reported by the devices. Open a room to rename it or adjust power, brightness, color, and white temperature for individual lights or the whole room, depending on what the lights support.
- **Room Presets** saves the current state of each light in a room so you can restore it later.
- **Timers** turn lights on or off, or apply a preset, after a countdown or at a time of day, once or every day. Assign a timer to individual lights, rooms, or the whole house, so the lights keep a routine while nobody is home.

## Panel preview

Open the [static Rooms preview](docs/panel-preview.html) in a browser from a local copy of this repository. It shows three sample rooms and seven lights, with warm icons marking the lights and rooms that are on.

## Quick start on Linux

You’ll need Docker Engine with Docker Compose and at least one WiZ light connected to the same local network as the Docker host. Clone or download this repository from GitHub, then run these commands from the repository root:

```sh
mkdir -p wiz-data
docker compose up -d --build
```

If you use standalone Compose, replace `docker compose` with `docker-compose` throughout.

1. Open <http://127.0.0.1:8000> on the Docker host. From another device on the same LAN, use the host’s LAN IP and port 8000.
2. Go to **Devices** and select **Discover Devices**.
3. Open **Rooms** and select a room to control its lights. Devices that report no room ID appear as **Unassigned** on the Devices page.

WiZ Panel has no sign-in. Keep it on a trusted network and avoid forwarding its port to the internet. To limit browser access to the Docker host, set `UVICORN_HOST=127.0.0.1`.

## Configuration

Set these options in a `.env` file next to `docker-compose.yml`, then run `docker compose up -d` to apply the changes.

| Variable | Default | Purpose |
| --- | --- | --- |
| `UVICORN_HOST` | `0.0.0.0` | Address the web server listens on |
| `UVICORN_PORT` | `8000` | Port the web server listens on |
| `WIZ_UID` | `1000` | User ID for the container process |
| `WIZ_GID` | `1000` | Group ID for the container process |

If the container cannot write to `wiz-data/`, run `id -u` and `id -g` as the user who owns the directory and use those values for `WIZ_UID` and `WIZ_GID`.

## Data and timers

SQLite stores discovered devices, names, room presets, and timers in `wiz-data/wiz_devices.db`. This file stays on the host when the container is rebuilt or replaced. To migrate an existing installation, stop the original app and copy its `wiz_devices.db` into `wiz-data/` before starting the container for the first time.

Timers are saved and re-armed when the app restarts. Firings missed while the app was stopped are skipped rather than run late: a daily timer moves on to its next time, and a one-off timer is disabled. A time of day that has already passed is scheduled for the next day. The container uses the host’s local time.

## Run directly with Python

For a Docker-free setup on Linux, use Python 3.12 and run these commands from the repository root:

```sh
python3 -m venv venv
. venv/bin/activate
python -m pip install -r requirements.txt
cd wiz_controller
python -m uvicorn main:app
```

Open <http://127.0.0.1:8000>. This setup uses `wiz_devices.db` in the repository root by default. Set `WIZ_DB_PATH` to an absolute path to use a different database.

## Compatibility

WiZ Panel works with devices that use the WiZ local protocol, including Philips WiZ Connected bulbs, light strips, plugs, and fixtures. Available controls depend on what each device reports: for example, a smart plug offers only power, a tunable-white bulb adds brightness and white temperature, and a full-color bulb adds RGB color.

Philips also sells Hue lights, which use a different system (Zigbee and the Hue Bridge) and are **not** supported.

## Troubleshooting

- **No lights discovered:** Check that the lights are powered and connected to the same local network as the host. Discovery uses UDP broadcast on port `38899`. Guest Wi-Fi, client isolation, or a separate VLAN can block it. The Compose configuration uses host networking so the container can broadcast on the LAN.
- **The web page does not load:** Run `docker compose logs -f` to check startup. If port 8000 is in use, set a different `UVICORN_PORT` and use that port in your browser.
- **Stopping or updating:** Use `docker compose stop` to stop the app. After updating the source, run `docker compose up -d --build` to rebuild and start it.

## Disclaimer

WiZ Panel is an independent open-source project. It is not affiliated with, endorsed by, or supported by Philips, WiZ, or Signify. Philips and WiZ are trademarks of their respective owners.
