# gdo-passthrough

A small carrier board that puts a plug-in ESP32 dev board on a Security+ 2.0 garage door opener, with **pass-through screw terminals** so the wall button and both safety-eye cables each get their own terminal instead of being doubled up in the opener's push-in holes.

It runs the open-source [ratgdo ESPHome firmware](https://github.com/ratgdo/esphome-ratgdo) unmodified: the board uses the same pins as the ratgdo32 config. Everything stays local. No cloud account, no subscription.

![Top view of the carrier](previews/pcb_top_3d.png)

This is not a ratgdo product and is not affiliated with ratgdo, Chamberlain or LiftMaster. The silkscreen and file names say "RATGDO32" only because the board is pin-compatible with that firmware config.

## Why

The opener's wall-button terminals are small push-in holes. With a wall button and two safety-eye cables sharing them, wires end up doubled in one hole and can short. This board moves every existing wire onto its own screw terminal and sends three clean jumpers back to the opener. The smart control is a bonus that rides on the same wires.

## What is on the board

80 x 58 mm, two layers, four M3 mounting holes. JLCPCB assembles everything, including the sockets, so there is no soldering.

| Part | Job |
|---|---|
| Q1 AO3400A + R7 (10k pull-down) | Pulls the opener's red data wire low from GPIO17 (transmit) |
| Q2 2N7002 + R8, R10 (10k), R15 (100k), D3 (5.1 V zener) | Level-shifts the 12 V red wire into GPIO21 (receive) |
| Q3 2N7002 + R9, R14 (10k), R16 (100k), D4 (5.1 V zener) | Level-shifts the safety-eye wire into GPIO4 |
| C1 100 nF | Decoupling on the dev board's 3V3 |
| J2 (3-pin) | TO OPENER: BLK / WHT / RED |
| J3, J4, J5 (2-pin) | WALL BTN, SENSOR 1, SENSOR 2 pass-through |
| J6, J7 (1 x 15 sockets) | The ESP32 dev board plugs in here |

The pass-through is copper only: `WALL BTN RED` joins `TO OPENER RED`, both `SENSOR BLK` join `TO OPENER BLK`, and every `WHT` is one ground. With the board unpowered, the wall button and the safety eyes still reach the opener. R7 keeps Q1 off whenever the ESP32 is not driving it, so a dead or booting board cannot jam the data line.

The schematic is in [`previews/schematic.pdf`](previews/schematic.pdf) and the parts list in [`fabrication/JLCPCB_BOM.csv`](fabrication/JLCPCB_BOM.csv).

## The dev board it expects

A 30-pin "ESP32 DevKit V1" style board (ESP-WROOM-32, 2 x 15 pins, rows 25.4 mm apart), USB end at the `<< USB THIS END` mark. Measured on the boards used here: 26.26 mm across the outside of the pins, 28.4 mm board width.

With the USB to the left, first pin at the USB end:

| Row | Pins |
|---|---|
| A (bottom, J6) | **3V3 GND** D15 D2 **D4** RX2 **TX2** D5 D18 D19 **D21** RX0 TX0 D22 D23 |
| B (top, J7) | VIN **GND** D13 D12 D14 D27 D26 D25 D33 D32 D35 D34 VN VP EN |

Bold pins are the ones the carrier uses (TX2 is GPIO17). Check your dev board's pin order against this before plugging it in: not every 30-pin board matches.

## Wiring

![Wiring diagram](docs/wiring.png)

The full install sheet, with steps, checks and a safety test, is [`docs/wiring.html`](docs/wiring.html) (open it in a browser).

Every existing wire comes off the opener and lands on the bottom terminals; three new jumpers run from `TO OPENER` back to the opener. The wire colours in the diagram are the ones found on the author's openers, where the safety-eye cable's red wire was the ground. **Yours may differ: follow which opener terminal each wire came out of, not its colour.**

## Firmware

[`firmware/garage-door.yaml`](firmware/garage-door.yaml) is an [ESPHome](https://esphome.io) config that pulls in the ratgdo component at a pinned commit (TX GPIO17, RX GPIO21, obstruction GPIO4, LED GPIO2, 4 MB flash). Each door gets a tiny file that only sets its name, for example [`firmware/left-door.yaml`](firmware/left-door.yaml).

```bash
cd firmware
cp secrets.yaml.example secrets.yaml   # fill in Wi-Fi and passwords; never commit it
esphome run left-door.yaml             # first flash over USB, later ones over Wi-Fi
```

The config serves a local web page and REST API behind a login, with no Home Assistant needed:

```
GET  http://<door>/cover/Door                 door state
POST http://<door>/cover/Door/open | close | stop
GET  http://<door>/binary_sensor/Obstruction  safety-eye state
POST http://<door>/light/Light/toggle
```

[`firmware/garage_client.py`](firmware/garage_client.py) is a small standard-library Python client for it. Note that a POST must carry a body, even an empty one: without a `Content-Length` header the board answers 411.

Use a plain-text editor for `secrets.yaml`. An editor that turns `"` into curly quotes will silently break the Wi-Fi name and password.

## Having boards made

Upload [`fabrication/garage-ratgdo-gerbers.zip`](fabrication/garage-ratgdo-gerbers.zip) to JLCPCB, turn on PCB assembly, and give it [`JLCPCB_BOM.csv`](fabrication/JLCPCB_BOM.csv) and [`JLCPCB_CPL.csv`](fabrication/JLCPCB_CPL.csv). Check every part's rotation in JLCPCB's placement preview before paying. As a data point, five assembled boards cost $77.95 delivered to the US in December 2026.

The KiCad project is generated by the scripts in [`scripts/`](scripts/) (KiCad 10 with its Python module), so a change is made in the script and the board is rebuilt, then checked with ERC and DRC ([`erc.rpt`](erc.rpt), [`drc.rpt`](drc.rpt): zero violations on this revision).

## Status

Revision 2.2. Five boards were built in December 2026 and three are installed on LiftMaster Security+ 2.0 openers (yellow learn button; the board was designed around a 98032MC).

Verified on those three: door state and position, open, close, the opener light, the safety-eye state, and that the wall button and eyes keep working through the pass-through.

Not verified yet:

- A logged obstruction-reversal test with the board installed. Do this yourself after installing: start the door closing, break the beam, and it must go back up. Repeat with the board's USB unplugged.
- Any opener other than this one model family.
- An enclosure. None is included for this board.

It will not work on Security+ 3.0 openers (white learn button), which no longer carry data on the wall-button wires.

## Safety

A garage door can injure people and damage property. This board can close a door with nobody watching. Keep the safety eyes connected and working, run the reversal test, and power the board from its own plug-in USB supply (its ground is tied to the opener's white terminal). You build and install this at your own risk.

## Voice assistants

The doors here are also opened by voice through a small MCP server in front of the boards' REST API. The server is not in this repo, but the lessons from getting an assistant to keep its open and close tools are in [`docs/assistant-connector-notes.md`](docs/assistant-connector-notes.md).

## Credits

- [ratgdo](https://github.com/ratgdo/esphome-ratgdo) by Paul Wieland and contributors: the firmware (GPL-2.0, fetched at build time, not included here) and the reverse engineering that makes any of this possible. If you want a finished board, buy one from them.
- [Kaldek/rat-ratgdo](https://github.com/Kaldek/rat-ratgdo) (MIT): the open schematic the transmit and receive stages follow. This board adds the zener clamps, pull-downs and pass-through terminals.

Designed by Andrew Sottile. Released under the [MIT licence](LICENSE), which here covers the hardware design files, scripts, firmware configuration and documentation.
