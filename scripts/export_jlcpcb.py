#!/usr/bin/env python3
"""Export full JLCPCB manufacturing package (Gerbers zip, BOM.csv, CPL.csv),
3D STEP model (for 3D-printed case), and high-res visual previews."""

import csv
import math
import pathlib
import subprocess
import xml.etree.ElementTree as ET
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
PCB = ROOT / "garage-ratgdo.kicad_pcb"
SCH = ROOT / "garage-ratgdo.kicad_sch"
NETLIST = ROOT / "netlist.xml"
FAB_DIR = ROOT / "fabrication"
GERBER_DIR = FAB_DIR / "gerbers"
PREVIEW_DIR = ROOT / "previews"


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{r.stdout}\n{r.stderr}")
    return r


def main():
    FAB_DIR.mkdir(parents=True, exist_ok=True)
    GERBER_DIR.mkdir(parents=True, exist_ok=True)
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Gerbers (standard 2-layer JLCPCB layer set)
    run([
        KICAD_CLI, "pcb", "export", "gerbers",
        "--output", str(GERBER_DIR) + "/",
        "--layers", "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts",
        "--subtract-soldermask",
        str(PCB),
    ])

    # 2. Excellon Drill files
    run([
        KICAD_CLI, "pcb", "export", "drill",
        "--output", str(GERBER_DIR) + "/",
        "--format", "excellon",
        "--excellon-units", "mm",
        "--generate-map",
        "--map-format", "gerberx2",
        str(PCB),
    ])

    # Zip Gerbers + Drill for direct drag-and-drop onto jlcpcb.com
    zip_path = FAB_DIR / "garage-ratgdo-gerbers.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(GERBER_DIR.iterdir()):
            if f.is_file():
                zf.write(f, f.name)

    # 3. Raw KiCad position file -> JLCPCB CPL.csv (Designator, Mid X, Mid Y, Layer, Rotation)
    raw_pos = FAB_DIR / "raw_pos.csv"
    run([
        KICAD_CLI, "pcb", "export", "pos",
        "--output", str(raw_pos),
        "--format", "csv",
        "--units", "mm",
        "--side", "front",
        str(PCB),
    ])

    run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "--output", str(NETLIST), str(SCH)])

    # Load BOM metadata (LCSC + Value + Footprint) from netlist.xml
    tree = ET.parse(NETLIST)
    root = tree.getroot()
    comps = {}
    for c in root.findall("./components/comp"):
        ref = c.attrib["ref"]
        val = c.findtext("value", "")
        fp = c.findtext("footprint", "").split(":")[-1]
        lcsc = ""
        for p in c.findall("./property"):
            if p.attrib.get("name") == "LCSC":
                lcsc = p.attrib.get("value", "")
        if not lcsc:
            continue
        comps[ref] = {"value": val, "footprint": fp, "lcsc": lcsc}

    # Build grouped JLCPCB BOM.csv by (footprint, lcsc) so identical parts share 1 feeder!
    grouped = {}
    for ref, meta in sorted(comps.items()):
        key = (meta["footprint"], meta["lcsc"])
        if key not in grouped:
            grouped[key] = {"comment": meta["value"], "refs": []}
        grouped[key]["refs"].append(ref)
    # Use clean generic comments for grouped identical parts
    for key, entry in grouped.items():
        if key[1] == "C8465":
            entry["comment"] = "WJ500V-5.08-2P"
        elif key[1] == "C318884":
            entry["comment"] = "TS-1187A-B-A-B"

    bom_path = FAB_DIR / "JLCPCB_BOM.csv"
    with bom_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (fp, lcsc), entry in sorted(grouped.items(), key=lambda x: x[1]["refs"][0]):
            w.writerow([entry["comment"], ",".join(entry["refs"]), fp, lcsc])

    # Build JLCPCB CPL.csv.
    # Rotation and position corrections were derived by comparing each KiCad footprint,
    # pad by pad, with the footprint JLCPCB's own library holds for the exact LCSC part
    # (EasyEDA API, https://easyeda.com/api/products/<LCSC>/components), 2026-12-03.
    #   rotation: JLCPCB angle = KiCad angle + offset
    #   origin:   JLCPCB places a part by the centre of its pads; where KiCad's footprint
    #             anchor is somewhere else, (dx, dy) is that centre in the footprint's own
    #             frame (mm, y down, footprint at 0 degrees).
    # Keyed by footprint name prefix; anything not listed needs no correction.
    FP_FIX = [
        # prefix,                              rot offset, (dx, dy)
        ("CP_EIA-3528-21_Kemet-B",                180, (0.0, 0.0)),     # C7198 has pad 1 on the right at zero degrees
        ("ESP32-WROOM-32E",                     270, (0.0, 3.74)),     # anchor is body centre, pads sit lower
        ("SOIC-16",                             270, (0.0, 0.0)),
        ("SOT-223",                             180, (0.0, 0.0)),
        ("SOT-23",                              180, (0.0, 0.0)),
        ("USB_C_Receptacle_HRO_TYPE-C-31-M-12",   0, (0.0, -1.4975)),
        ("LED_0603",                              0, (0.0, 0.0)),      # cathode on the same end in both (KT-0603 parts number it pad 2)
        ("D_SOD-123",                             0, (0.0, 0.0)),      # pad 1 = cathode in both libraries
        ("SW_Push_1P1T_XKB_TS-1187A",             0, (0.0, 0.0)),
        ("PinSocket_1x15_P2.54mm",              270, (0.0, 17.78)),    # anchor is pin 1, JLCPCB uses the middle
        ("TerminalBlock_Phoenix_MKDS-1,5-3-5.08", 0, (5.08, 0.0)),     # anchor is pin 1, JLCPCB uses the middle
        ("TerminalBlock_Phoenix_MKDS-1,5-2-5.08", 0, (2.54, 0.0)),
    ]

    def fix_for(footprint_name):
        for prefix, rot_off, origin in FP_FIX:
            if footprint_name.startswith(prefix):
                return rot_off, origin
        return 0, (0.0, 0.0)

    cpl_path = FAB_DIR / "JLCPCB_CPL.csv"
    with raw_pos.open() as rf, cpl_path.open("w", newline="") as wf:
        r = csv.DictReader(rf)
        w = csv.writer(wf)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for row in r:
            ref = row["Ref"]
            if ref not in comps:
                continue  # skip M3 mounting holes
            rot_off, (dx, dy) = fix_for(comps[ref]["footprint"])
            rk = float(row["Rot"])
            t = math.radians(rk)
            # footprint-frame offset -> board frame (KiCad rotates counter-clockwise, y down)
            bx = dx * math.cos(t) + dy * math.sin(t)
            by = -dx * math.sin(t) + dy * math.cos(t)
            x = float(row["PosX"]) + bx
            y = float(row["PosY"]) - by  # the position file's Y axis points up
            rot = (rk + rot_off) % 360.0
            layer = "Top" if row["Side"].lower() in ("top", "front") else "Bottom"
            w.writerow([ref, f"{x:.4f}mm", f"{y:.4f}mm", layer, f"{rot:.1f}"])
    raw_pos.unlink(missing_ok=True)

    # 4. 3D STEP model for designing the 3D-printed snap-fit enclosure!
    step_path = FAB_DIR / "garage-ratgdo.step"
    run([
        KICAD_CLI, "pcb", "export", "step",
        "--output", str(step_path),
        "--subst-models",
        str(PCB),
    ])

    # 5. Render visual previews (3D top, 3D angle, 3D bottom, schematic SVG/PDF)
    run([
        KICAD_CLI, "pcb", "render",
        "--output", str(PREVIEW_DIR / "pcb_top_3d.png"),
        "--width", "1600", "--height", "1200",
        "--side", "top", "--perspective", "--quality", "high",
        str(PCB),
    ])
    run([
        KICAD_CLI, "pcb", "render",
        "--output", str(PREVIEW_DIR / "pcb_iso_3d.png"),
        "--width", "1600", "--height", "1200",
        "--rotate", "-35,0,25", "--perspective", "--quality", "high",
        str(PCB),
    ])
    run([
        KICAD_CLI, "pcb", "render",
        "--output", str(PREVIEW_DIR / "pcb_bottom_3d.png"),
        "--width", "1600", "--height", "1200",
        "--side", "bottom", "--perspective", "--quality", "high",
        str(PCB),
    ])
    run([
        KICAD_CLI, "sch", "export", "pdf",
        "--output", str(PREVIEW_DIR / "schematic.pdf"),
        str(SCH),
    ])

    print("Export complete:")
    for p in [zip_path, bom_path, cpl_path, step_path, PREVIEW_DIR / "pcb_top_3d.png", PREVIEW_DIR / "pcb_iso_3d.png", PREVIEW_DIR / "pcb_bottom_3d.png", PREVIEW_DIR / "schematic.pdf"]:
        print(f"  {p.name:28s} {p.stat().st_size:>10,d} bytes")


if __name__ == "__main__":
    main()
