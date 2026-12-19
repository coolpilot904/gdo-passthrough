#!/usr/bin/env python3
"""Generate a clean, ERC-verified KiCad 10 schematic (.kicad_sch) and project (.kicad_pro)
for the Garage RATGDO32 All-in-One + Pass-Through Breakout PCB."""

import json
import pathlib
import re
import uuid

OUT_DIR = pathlib.Path(__file__).resolve().parents[1]
SYM_DIR = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols")

ROOT_UUID = "9a7d3200-1111-4000-8000-000000000001"
PROJECT_NAME = "garage-ratgdo"


def uid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"garage-ratgdo.{seed}"))


def extract_raw_symbol(lib_file: str, sym_name: str) -> str:
    text = (SYM_DIR / lib_file).read_text()
    pat = f'(symbol "{sym_name}"'
    idx = text.find(pat)
    if idx == -1:
        raise ValueError(f"Symbol {sym_name} not found in {lib_file}")
    depth = 0
    for i in range(idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[idx : i + 1]
    raise ValueError(f"Unbalanced parens for {sym_name}")


def flatten_symbol(lib_name: str, lib_file: str, sym_name: str) -> str:
    """Extract a symbol from KiCad's .kicad_sym and resolve (extends ...) so it is
    self-contained inside (lib_symbols ...)."""
    raw = extract_raw_symbol(lib_file, sym_name)
    m = re.search(r'\(extends "([^"]+)"\)', raw)
    if m:
        parent_name = m.group(1)
        parent = extract_raw_symbol(lib_file, parent_name)
        # Keep child's properties, take parent's graphics/pins sub-symbols
        sub_syms = []
        pos = 0
        while True:
            idx = parent.find(f'(symbol "{parent_name}_', pos)
            if idx == -1:
                break
            depth = 0
            for i in range(idx, len(parent)):
                if parent[i] == "(":
                    depth += 1
                elif parent[i] == ")":
                    depth -= 1
                    if depth == 0:
                        chunk = parent[idx : i + 1]
                        chunk = chunk.replace(f'(symbol "{parent_name}_', f'(symbol "{sym_name}_', 1)
                        sub_syms.append(chunk)
                        pos = i + 1
                        break
        # Copy pin_numbers / pin_names / in_bom / on_board flags from parent using balanced parens
        flags = []
        for tag in ("pin_numbers", "pin_names", "in_bom", "on_board"):
            tidx = parent.find(f"({tag}")
            if tidx != -1 and f"({tag}" not in raw:
                d = 0
                for j in range(tidx, len(parent)):
                    if parent[j] == "(":
                        d += 1
                    elif parent[j] == ")":
                        d -= 1
                        if d == 0:
                            flags.append(parent[tidx : j + 1])
                            break
        # Strip (extends "...") from child and append sub_syms before final ')'
        merged = re.sub(r'\s*\(extends "[^"]+"\)', "", raw)
        insert_str = "\n\t\t\t" + "\n\t\t\t".join(flags + sub_syms) + "\n\t\t"
        merged = merged[:-1] + insert_str + ")"
        raw = merged

    # Prefix top-level symbol name with lib_name:
    raw = raw.replace(f'(symbol "{sym_name}"', f'(symbol "{lib_name}:{sym_name}"', 1)
    return raw


def get_symbol_pins(lib_file: str, sym_name: str) -> dict:
    """Return {pin_number: (x, y, name, ptype, raw_num)} in symbol-local coordinates (KiCad Y-up)."""
    raw = extract_raw_symbol(lib_file, sym_name)
    m = re.search(r'\(extends "([^"]+)"\)', raw)
    if m:
        raw = extract_raw_symbol(lib_file, m.group(1))
    pins = {}
    for match in re.finditer(
        r'\(pin\s+(\S+)\s+\S+\s+\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\).*?\(name\s+"([^"]*)"[^)]*\).*?\(number\s+"([^"]*)"',
        raw,
        re.S,
    ):
        ptype, x, y, rot, name, num = match.groups()
        if num.startswith("[") and num.endswith("]"):
            for sub in num[1:-1].split(","):
                pins[sub.strip()] = (float(x), float(y), name, ptype, sub.strip())
        else:
            pins[num] = (float(x), float(y), name, ptype, num)
    return pins


def pin_world(cx: float, cy: float, angle: int, px: float, py: float):
    """Transform symbol-local (px, py) (Y-up) into schematic world (wx, wy) (Y-down)."""
    if angle == 0:
        rx, ry = px, -py
    elif angle == 90:
        rx, ry = -py, -px
    elif angle == 180:
        rx, ry = -px, py
    elif angle == 270:
        rx, ry = py, px
    else:
        raise ValueError(f"Unsupported angle {angle}")
    return (round(cx + rx, 4), round(cy + ry, 4))


class SchematicBuilder:
    def __init__(self):
        self.lib_defs = {}
        self.pin_cache = {}
        self.symbols = []
        self.wires = []
        self.labels = []
        self.no_connects = []
        self.junctions = []
        self.texts = []
        self.pwr_idx = 0

    def ensure_lib(self, lib_id: str, lib_file: str):
        if lib_id not in self.lib_defs:
            lib_name, sym_name = lib_id.split(":")
            self.lib_defs[lib_id] = flatten_symbol(lib_name, lib_file, sym_name)
            self.pin_cache[lib_id] = get_symbol_pins(lib_file, sym_name)

    def add_sym(
        self,
        ref: str,
        lib_id: str,
        lib_file: str,
        value: str,
        x: float,
        y: float,
        angle: int = 0,
        footprint: str = "",
        lcsc: str = "",
        ref_offset=(0, -3.81),
        val_offset=(0, 3.81),
        in_bom: bool = True,
        on_board: bool = True,
        hide_val: bool = False,
    ):
        self.ensure_lib(lib_id, lib_file)
        u = uid(f"sym.{ref}.{x}.{y}")
        pins_map = {}
        pin_uuid_lines = []
        for pnum, (px, py, pname, ptype, _raw) in self.pin_cache[lib_id].items():
            wx, wy = pin_world(x, y, angle, px, py)
            pins_map[pnum] = (wx, wy)
            pin_uuid_lines.append(f'\t\t(pin "{pnum}" (uuid "{uid(f"pin.{ref}.{pnum}")}"))')

        rx, ry = round(x + ref_offset[0], 4), round(y + ref_offset[1], 4)
        vx, vy = round(x + val_offset[0], 4), round(y + val_offset[1], 4)
        hide_ref_str = "\n\t\t\t(hide yes)" if ref.startswith("#") else ""
        hide_val_str = "\n\t\t\t(hide yes)" if hide_val else ""

        extra_props = ""
        if lcsc:
            extra_props += f"""
		(property "LCSC" "{lcsc}"
			(at {x} {y} 0)
			(hide yes)
			(effects (font (size 1.27 1.27)))
		)"""

        sym_sexp = f"""	(symbol
		(lib_id "{lib_id}")
		(at {x} {y} {angle})
		(unit 1)
		(exclude_from_sim no)
		(in_bom {"yes" if in_bom else "no"})
		(on_board {"yes" if on_board else "no"})
		(dnp no)
		(uuid "{u}")
		(property "Reference" "{ref}"
			(at {rx} {ry} 0){hide_ref_str}
			(effects (font (size 1.27 1.27)))
		)
		(property "Value" "{value}"
			(at {vx} {vy} 0){hide_val_str}
			(effects (font (size 1.27 1.27)))
		)
		(property "Footprint" "{footprint}"
			(at {x} {y} 0)
			(hide yes)
			(effects (font (size 1.27 1.27)))
		)
		(property "Datasheet" ""
			(at {x} {y} 0)
			(hide yes)
			(effects (font (size 1.27 1.27)))
		){extra_props}
{chr(10).join(pin_uuid_lines)}
		(instances
			(project "{PROJECT_NAME}"
				(path "/{ROOT_UUID}"
					(reference "{ref}")
					(unit 1)
				)
			)
		)
	)"""
        self.symbols.append(sym_sexp)
        return pins_map

    def wire(self, p1, p2):
        if p1 == p2:
            return
        u = uid(f"wire.{len(self.wires)}.{p1}.{p2}")
        self.wires.append(
            f'\t(wire (pts (xy {p1[0]} {p1[1]}) (xy {p2[0]} {p2[1]})) (stroke (width 0) (type default)) (uuid "{u}"))'
        )

    def label(self, name: str, pt, angle: int = 0, justify="left"):
        u = uid(f"lbl.{len(self.labels)}.{name}.{pt}")
        self.labels.append(
            f'\t(label "{name}" (at {pt[0]} {pt[1]} {angle}) (effects (font (size 1.27 1.27)) (justify {justify} bottom)) (uuid "{u}"))'
        )

    def net_stub(self, pt, name: str, dx: float = 5.08, dy: float = 0.0):
        end = (round(pt[0] + dx, 4), round(pt[1] + dy, 4))
        self.wire(pt, end)
        ang = 0 if dx >= 0 else 180
        just = "left" if dx >= 0 else "right"
        self.label(name, end, angle=ang, justify=just)

    def pwr(self, rail: str, pt, dx: float = 0.0, dy: float = -2.54):
        self.pwr_idx += 1
        ref = f"#PWR{self.pwr_idx:03d}"
        if rail == "GND":
            angle = 0
            val_off = (0, 3.81)
        elif rail in ("+3V3", "+5V"):
            angle = 0
            val_off = (0, -3.81)
        else:
            angle = 0
            val_off = (0, -3.81)
        end = (round(pt[0] + dx, 4), round(pt[1] + dy, 4))
        if end != pt:
            self.wire(pt, end)
        self.add_sym(
            ref=ref,
            lib_id=f"power:{rail}",
            lib_file="power.kicad_sym",
            value=rail,
            x=end[0],
            y=end[1],
            angle=angle,
            val_offset=val_off,
            in_bom=False,
            on_board=False,
        )
        return end

    def pwr_flag(self, pt):
        self.pwr_idx += 1
        ref = f"#FLG{self.pwr_idx:03d}"
        self.add_sym(
            ref=ref,
            lib_id="power:PWR_FLAG",
            lib_file="power.kicad_sym",
            value="PWR_FLAG",
            x=pt[0],
            y=pt[1],
            angle=0,
            val_offset=(0, -3.81),
            in_bom=False,
            on_board=False,
        )

    def nc(self, pt):
        u = uid(f"nc.{len(self.no_connects)}.{pt}")
        self.no_connects.append(f'\t(no_connect (at {pt[0]} {pt[1]}) (uuid "{u}"))')

    def junction(self, pt):
        u = uid(f"junc.{len(self.junctions)}.{pt}")
        self.junctions.append(
            f'\t(junction (at {pt[0]} {pt[1]}) (diameter 0) (color 0 0 0 0) (uuid "{u}"))'
        )

    def note(self, text: str, x: float, y: float, size: float = 2.0):
        u = uid(f"txt.{len(self.texts)}.{x}.{y}")
        esc = text.replace('"', '\\"').replace("\n", "\\n")
        self.texts.append(
            f'\t(text "{esc}" (exclude_from_sim no) (at {x} {y} 0) (effects (font (size {size} {size}) (bold yes)) (justify left)) (uuid "{u}"))'
        )

    def render(self) -> str:
        libs = "\n".join("\t\t" + v.replace("\n", "\n\t\t") for v in self.lib_defs.values())
        body = "\n".join(
            self.texts
            + self.symbols
            + self.wires
            + self.junctions
            + self.labels
            + self.no_connects
        )
        return f"""(kicad_sch
	(version 20250610)
	(generator "eeschema")
	(generator_version "10.0")
	(uuid "{ROOT_UUID}")
	(paper "A3")
	(title_block
		(title "Garage RATGDO32 Dev-Board Carrier + Pass-Through Breakout")
		(date "2026-12-03")
		(rev "2.0")
		(company "Andrew Sottile - LiftMaster 98032MC Security+ 2.0")
		(comment 1 "Sockets for a 30-pin ESP32 DevKit V1 + AO3400A/2N7002 + 5.08mm Pass-Through Terminals")
		(comment 2 "Pin-compatible with esphome-ratgdo v32board.yaml (TX=IO17, RX=IO21, OBS=IO4, LED=IO2 on the dev board)")
	)
	(lib_symbols
{libs}
	)
{body}
	(sheet_instances
		(path "/"
			(page "1")
		)
	)
)
"""


def build():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    s = SchematicBuilder()

    # =========================================================================
    # SECTION 1: SOCKETS FOR A 30-PIN "ESP32 DEVKIT V1" DEV BOARD (15 pins per side)
    # The dev board brings its own ESP32, USB, regulator, reset circuit and LEDs.
    # Row A (bottom row with the USB to the left), USB end first:
    #   3V3 GND D15 D2 D4 RX2 TX2 D5 D18 D19 D21 RX0 TX0 D22 D23
    # Row B (top row), USB end first:
    #   VIN GND D13 D12 D14 D27 D26 D25 D33 D32 D35 D34 VN VP EN
    # Everything the garage circuit uses is on row A; row B holds the board up
    # and adds a second ground.
    # =========================================================================
    s.note("1. ESP32 DEVKIT V1 (30-PIN) SOCKETS", 25.4, 22.86, 2.2)
    fp_sock = "Connector_PinSocket_2.54mm:PinSocket_1x15_P2.54mm_Vertical"
    SOCK_LCSC = "C2932676"   # Kinghelm KH-2.54FH-1X15P-H8.5, 1x15 female header, 8.5 mm tall

    j6 = s.add_sym("J6", "Connector_Generic:Conn_01x15", "Connector_Generic.kicad_sym",
                   "SOCKET_1x15_ROW_A", 76.20, 71.12, 0, footprint=fp_sock, lcsc=SOCK_LCSC,
                   ref_offset=(0, -21.59), val_offset=(0, 21.59))
    s.wire(j6["1"], (j6["1"][0] - 5.08, j6["1"][1]))
    v33 = s.pwr("+3V3", (j6["1"][0] - 5.08, j6["1"][1]), dx=0, dy=-5.08)
    s.pwr_flag(v33)
    s.wire(j6["2"], (j6["2"][0] - 12.70, j6["2"][1]))
    g6 = s.pwr("GND", (j6["2"][0] - 12.70, j6["2"][1]), dx=0, dy=40.64)
    s.pwr_flag(g6)
    s.net_stub(j6["5"], "GDO_OBST_IN", dx=-7.62)   # D4  (GPIO4)
    s.net_stub(j6["7"], "GDO_TX", dx=-7.62)        # TX2 (GPIO17)
    s.net_stub(j6["11"], "GDO_RX", dx=-7.62)       # D21 (GPIO21)
    for pnum, pt_ in j6.items():
        if pnum not in ("1", "2", "5", "7", "11"):
            s.nc(pt_)

    j7 = s.add_sym("J7", "Connector_Generic:Conn_01x15", "Connector_Generic.kicad_sym",
                   "SOCKET_1x15_ROW_B", 127.00, 71.12, 0, footprint=fp_sock, lcsc=SOCK_LCSC,
                   ref_offset=(0, -21.59), val_offset=(0, 21.59))
    s.wire(j7["2"], (j7["2"][0] - 7.62, j7["2"][1]))
    s.pwr("GND", (j7["2"][0] - 7.62, j7["2"][1]), dx=0, dy=40.64)
    for pnum, pt_ in j7.items():
        if pnum != "2":
            s.nc(pt_)

    c1 = s.add_sym("C1", "Device:C", "Device.kicad_sym", "100nF", 165.10, 71.12, 0,
                   footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C14663",
                   ref_offset=(2.54, -1.27), val_offset=(2.54, 1.27))
    s.pwr("+3V3", c1["1"], dx=0, dy=-2.54)
    s.pwr("GND", c1["2"], dx=0, dy=2.54)

    # =========================================================================
    # SECTION 4: SECURITY+ 2.0 MOSFET INTERFACE & PASS-THROUGH BREAKOUT (RIGHT)
    # =========================================================================
    s.note("4. SECURITY+ 2.0 MOSFETS & 5.08mm PASS-THROUGH TERMINALS", 279.40, 22.86, 2.2)

    # TX: Q1 AO3400A (GPIO17 -> GDO_CTRL Red) + 10k pull-down R7
    q1 = s.add_sym("Q1", "Transistor_FET:AO3400A", "Transistor_FET.kicad_sym", "AO3400A",
                   302.26, 48.26, 0, footprint="Package_TO_SOT_SMD:SOT-23", lcsc="C20917",
                   ref_offset=(5.08, -1.27), val_offset=(5.08, 1.27))
    r7 = s.add_sym("R7", "Device:R", "Device.kicad_sym", "10k", 289.56, 55.88, 0,
                   footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
                   ref_offset=(-5.08, -1.27), val_offset=(-5.08, 1.27))
    s.wire(q1["1"], (289.56, q1["1"][1]))
    s.wire((289.56, q1["1"][1]), r7["1"])
    s.junction((289.56, q1["1"][1]))
    s.net_stub((289.56, q1["1"][1]), "GDO_TX", dx=-7.62)
    s.pwr("GND", r7["2"], dx=0, dy=2.54)
    s.pwr("GND", q1["2"], dx=0, dy=2.54)
    s.net_stub(q1["3"], "GDO_CTRL", dx=7.62)

    # RX: Q2 2N7002 (GDO_CTRL Red -> 10k R10 -> Gate, clamped by D3/R15; Drain -> GPIO21 + 10k R8 to +3V3)
    q2 = s.add_sym("Q2", "Transistor_FET:2N7002", "Transistor_FET.kicad_sym", "2N7002",
                   302.26, 86.36, 0, footprint="Package_TO_SOT_SMD:SOT-23", lcsc="C8545",
                   ref_offset=(5.08, -1.27), val_offset=(5.08, 1.27))
    r10 = s.add_sym("R10", "Device:R", "Device.kicad_sym", "10k", 279.40, 86.36, 90,
                    footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
                    ref_offset=(0, -3.0), val_offset=(0, 3.0))
    r8 = s.add_sym("R8", "Device:R", "Device.kicad_sym", "10k", 304.80, 73.66, 0,
                   footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
                   ref_offset=(2.54, -1.27), val_offset=(2.54, 1.27))
    s.wire(r10["2"], q2["1"])

    # Gate protection: 10k series (R10) + 100k pull-down (R15) + 5.1V zener clamp (D3).
    # The gate never sees more than ~5.1V whatever the opener line voltage is, and it
    # is held low when the terminals are left unwired.
    gy = q2["1"][1]
    r15 = s.add_sym("R15", "Device:R", "Device.kicad_sym", "100k", 287.02, gy + 7.62, 0,
                    footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25803",
                    ref_offset=(-3.81, -1.27), val_offset=(-3.81, 1.27))
    s.wire((287.02, gy), r15["1"])
    s.junction((287.02, gy))
    s.pwr("GND", r15["2"], dx=0, dy=2.54)
    d3 = s.add_sym("D3", "Device:D_Zener", "Device.kicad_sym", "BZT52C5V1", 292.10, gy + 6.35, 270,
                   footprint="Diode_SMD:D_SOD-123", lcsc="C173407",
                   ref_offset=(3.81, -1.27), val_offset=(5.08, 1.27))
    s.wire((292.10, gy), d3["1"])  # pin 1 = Cathode on the gate
    s.junction((292.10, gy))
    s.pwr("GND", d3["2"], dx=0, dy=2.54)  # pin 2 = Anode
    s.net_stub(r10["1"], "GDO_CTRL", dx=-7.62)
    s.pwr("GND", q2["2"], dx=0, dy=2.54)
    s.wire(q2["3"], r8["2"])
    s.pwr("+3V3", r8["1"], dx=0, dy=-2.54)
    s.junction(q2["3"])
    s.net_stub(q2["3"], "GDO_RX", dx=7.62)

    # OBS: Q3 2N7002 (GDO_OBS Black -> 10k R14 -> Gate, clamped by D4/R16; Drain -> GPIO4 + 10k R9 to +3V3)
    q3 = s.add_sym("Q3", "Transistor_FET:2N7002", "Transistor_FET.kicad_sym", "2N7002",
                   302.26, 124.46, 0, footprint="Package_TO_SOT_SMD:SOT-23", lcsc="C8545",
                   ref_offset=(5.08, -1.27), val_offset=(5.08, 1.27))
    r14 = s.add_sym("R14", "Device:R", "Device.kicad_sym", "10k", 279.40, 124.46, 90,
                    footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
                    ref_offset=(0, -3.0), val_offset=(0, 3.0))
    r9 = s.add_sym("R9", "Device:R", "Device.kicad_sym", "10k", 304.80, 111.76, 0,
                   footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
                   ref_offset=(2.54, -1.27), val_offset=(2.54, 1.27))
    s.wire(r14["2"], q3["1"])

    # Gate protection: 10k series (R14) + 100k pull-down (R16) + 5.1V zener clamp (D4).
    # The gate never sees more than ~5.1V whatever the opener line voltage is, and it
    # is held low when the terminals are left unwired.
    gy = q3["1"][1]
    r16 = s.add_sym("R16", "Device:R", "Device.kicad_sym", "100k", 287.02, gy + 7.62, 0,
                    footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25803",
                    ref_offset=(-3.81, -1.27), val_offset=(-3.81, 1.27))
    s.wire((287.02, gy), r16["1"])
    s.junction((287.02, gy))
    s.pwr("GND", r16["2"], dx=0, dy=2.54)
    d4 = s.add_sym("D4", "Device:D_Zener", "Device.kicad_sym", "BZT52C5V1", 292.10, gy + 6.35, 270,
                   footprint="Diode_SMD:D_SOD-123", lcsc="C173407",
                   ref_offset=(3.81, -1.27), val_offset=(5.08, 1.27))
    s.wire((292.10, gy), d4["1"])  # pin 1 = Cathode on the gate
    s.junction((292.10, gy))
    s.pwr("GND", d4["2"], dx=0, dy=2.54)  # pin 2 = Anode
    s.net_stub(r14["1"], "GDO_OBS", dx=-7.62)
    s.pwr("GND", q3["2"], dx=0, dy=2.54)
    s.wire(q3["3"], r9["2"])
    s.pwr("+3V3", r9["1"], dx=0, dy=-2.54)
    s.junction(q3["3"])
    s.net_stub(q3["3"], "GDO_OBST_IN", dx=7.62)

    # Pass-Through 5.08mm Screw Terminals (J2=Opener 3P, J3=Wall 2P, J4=Sens1 2P, J5=Sens2 2P)
    fp_2p = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal"
    fp_3p = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-3-5.08_1x03_P5.08mm_Horizontal"

    j2 = s.add_sym("J2", "Connector:Screw_Terminal_01x03", "Connector.kicad_sym",
                   "TO_OPENER_3P", 370.84, 53.34, 0, footprint=fp_3p, lcsc="C72334",
                   ref_offset=(0, -6.35), val_offset=(0, 6.35))
    s.net_stub(j2["1"], "GDO_CTRL", dx=-10.16)
    s.pwr("GND", j2["2"], dx=-5.08, dy=2.54)
    s.net_stub(j2["3"], "GDO_OBS", dx=-10.16)

    j3 = s.add_sym("J3", "Connector:Screw_Terminal_01x02", "Connector.kicad_sym",
                   "WALL_BTN_2P", 370.84, 83.82, 0, footprint=fp_2p, lcsc="C8465",
                   ref_offset=(0, -5.08), val_offset=(0, 6.35))
    s.net_stub(j3["1"], "GDO_CTRL", dx=-10.16)
    s.pwr("GND", j3["2"], dx=-5.08, dy=2.54)

    j4 = s.add_sym("J4", "Connector:Screw_Terminal_01x02", "Connector.kicad_sym",
                   "SENSOR_1_2P", 370.84, 111.76, 0, footprint=fp_2p, lcsc="C8465",
                   ref_offset=(0, -5.08), val_offset=(0, 6.35))
    s.net_stub(j4["1"], "GDO_OBS", dx=-10.16)
    s.pwr("GND", j4["2"], dx=-5.08, dy=2.54)

    j5 = s.add_sym("J5", "Connector:Screw_Terminal_01x02", "Connector.kicad_sym",
                   "SENSOR_2_2P", 370.84, 139.70, 0, footprint=fp_2p, lcsc="C8465",
                   ref_offset=(0, -5.08), val_offset=(0, 6.35))
    s.net_stub(j5["1"], "GDO_OBS", dx=-10.16)
    s.pwr("GND", j5["2"], dx=-5.08, dy=2.54)

    # 4x M3 Mounting Holes (in_bom=False, on_board=True for clean schematic <-> PCB parity)
    for idx, h_ref in enumerate(("H1", "H2", "H3", "H4")):
        s.add_sym(h_ref, "Mechanical:MountingHole", "Mechanical.kicad_sym", "M3",
                  345.44 + idx * 12.70, 172.72, 0,
                  footprint="MountingHole:MountingHole_3.2mm_M3",
                  ref_offset=(0, -3.81), val_offset=(0, 3.81),
                  in_bom=False, on_board=True)

    # Write .kicad_sch
    sch_path = OUT_DIR / f"{PROJECT_NAME}.kicad_sch"
    sch_path.write_text(s.render())

    # Write minimal .kicad_pro
    pro_path = OUT_DIR / f"{PROJECT_NAME}.kicad_pro"
    pro = {
        "board": {
            "design_settings": {
                "rules": {
                    "min_clearance": 0.15,
                    "min_track_width": 0.15,
                    "min_via_annular_width": 0.15,
                    "min_via_diameter": 0.5,
                    "min_through_hole_diameter": 0.3,
                    "min_copper_edge_clearance": 0.3,
                    "min_silk_clearance": 0.15,
                }
            }
        },
        "meta": {"filename": f"{PROJECT_NAME}.kicad_pro", "version": 3},
        "net_settings": {
            "classes": [
                {
                    "name": "Default",
                    "clearance": 0.2,
                    "track_width": 0.25,
                    "via_diameter": 0.6,
                    "via_drill": 0.3,
                },
                {
                    "name": "Power",
                    "clearance": 0.25,
                    "track_width": 0.8,
                    "via_diameter": 0.8,
                    "via_drill": 0.4,
                },
            ]
        },
        "schematic": {
            "legacy_lib_dir": "",
            "legacy_lib_list": [],
        },
    }
    pro_path.write_text(json.dumps(pro, indent=2) + "\n")
    print(f"Wrote {sch_path} and {pro_path}")


if __name__ == "__main__":
    build()
