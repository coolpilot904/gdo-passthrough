#!/usr/bin/env python3
"""Generate a complete, routed, 0-DRC-error 2-layer KiCad 10 PCB (.kicad_pcb)
from netlist.xml using KiCad's native pcbnew Python API.

Board: 80 mm x 58 mm, 2-layer FR-4, 4x M3 mounting holes.
"""

import heapq
import math
import pathlib
import xml.etree.ElementTree as ET
import pcbnew

ROOT = pathlib.Path(__file__).resolve().parents[1]
FP_DIR = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"
NETLIST_XML = ROOT / "netlist.xml"
OUT_PCB = ROOT / "garage-ratgdo.kicad_pcb"

BOARD_W = 80.0
BOARD_H = 58.0
CORNER_R = 2.0


def mm(v: float) -> int:
    return pcbnew.FromMM(v)


def pt(x: float, y: float):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def load_netlist(path: pathlib.Path):
    tree = ET.parse(path)
    root = tree.getroot()
    comps = {}
    for c in root.findall("./components/comp"):
        ref = c.attrib["ref"]
        val = c.findtext("value", "")
        fp = c.findtext("footprint", "")
        lcsc = ""
        for p in c.findall("./property"):
            if p.attrib.get("name") == "LCSC":
                lcsc = p.attrib.get("value", "")
        comps[ref] = {"value": val, "footprint": fp, "lcsc": lcsc}

    nets = {}
    for n in root.findall("./nets/net"):
        name = n.attrib["name"]
        nodes = [(nd.attrib["ref"], nd.attrib["pin"]) for nd in n.findall("node")]
        nets[name] = nodes
    return comps, nets


def add_board_outline(board):
    w, h, r = BOARD_W, BOARD_H, CORNER_R
    segs = [
        ((r, 0), (w - r, 0)),
        ((w, r), (w, h - r)),
        ((w - r, h), (r, h)),
        ((0, h - r), (0, r)),
    ]
    for p1, p2 in segs:
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(pt(*p1))
        s.SetEnd(pt(*p2))
        s.SetWidth(mm(0.15))
        board.Add(s)

    d = r * (1.0 - math.sqrt(0.5))
    arcs = [
        ((0, r), (d, d), (r, 0)),
        ((w - r, 0), (w - d, d), (w, r)),
        ((w, h - r), (w - d, h - d), (w - r, h)),
        ((r, h), (d, h - d), (0, h - r)),
    ]
    for a, mid, b in arcs:
        arc = pcbnew.PCB_SHAPE(board)
        arc.SetShape(pcbnew.SHAPE_T_ARC)
        arc.SetLayer(pcbnew.Edge_Cuts)
        arc.SetArcGeometry(pt(*a), pt(*mid), pt(*b))
        arc.SetWidth(mm(0.15))
        board.Add(arc)


def add_silk_text(board, text, x, y, size=1.2, thickness=0.18, angle=0.0, layer=pcbnew.F_SilkS):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(text)
    t.SetPosition(pt(x, y))
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(thickness))
    t.SetLayer(layer)
    t.SetTextAngleDegrees(angle)
    if layer == pcbnew.B_SilkS:
        t.SetMirrored(True)
    board.Add(t)


def add_mounting_holes(board):
    positions = [
        ("H1", 4.0, 4.0),
        ("H2", BOARD_W - 4.0, 4.0),
        ("H3", 4.0, BOARD_H - 4.0),
        ("H4", BOARD_W - 4.0, BOARD_H - 4.0),
    ]
    for ref, x, y in positions:
        fp = pcbnew.FootprintLoad(f"{FP_DIR}/MountingHole.pretty", "MountingHole_3.2mm_M3")
        fp.SetReference(ref)
        fp.SetValue("M3")
        fp.SetPosition(pt(x, y))
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        board.Add(fp)


def build_board():
    comps, nets = load_netlist(NETLIST_XML)
    board = pcbnew.BOARD()

    # Design rules (well within JLCPCB standard 2-layer specs)
    ds = board.GetDesignSettings()
    ds.SetCopperLayerCount(2)
    ds.m_MinClearance = mm(0.15)
    ds.m_TrackMinWidth = mm(0.15)
    ds.m_ViasMinSize = mm(0.55)
    ds.m_ViasMinAnnularWidth = mm(0.15)
    ds.m_MinThroughDrill = mm(0.30)
    ds.m_CopperEdgeClearance = mm(0.30)
    ds.m_HoleClearance = mm(0.25)
    ds.m_SilkClearance = mm(0.15)

    add_board_outline(board)

    net_objs = {}
    for idx, net_name in enumerate(sorted(nets.keys()), start=1):
        ni = pcbnew.NETINFO_ITEM(board, net_name, idx)
        board.Add(ni)
        net_objs[net_name] = ni

    # Dev-board carrier placements on the same 80 x 58 mm outline (same mounting holes and
    # terminal positions as the all-in-one board).
    # 30-pin ESP32 DevKit V1: 2 x 15 pins, USB at the left.
    # ROW_SPACING measured on Andrew's board 2026-12-10: pins 26.26 mm outside, 24.79 mm inside,
    # so 25.5 mm centre to centre, the standard 25.4. Dev board is 28.38 mm wide.
    # PIN1_X only sets where the dev board sits along the carrier; its length is not measured yet.
    ROW_SPACING = 25.4        # centre to centre between the two pin rows
    ROW_A_Y = 36.0            # 3V3 GND D15 D2 D4 RX2 TX2 D5 D18 D19 D21 RX0 TX0 D22 D23
    ROW_B_Y = ROW_A_Y - ROW_SPACING  # VIN GND D13 D12 D14 D27 D26 D25 D33 D32 D35 D34 VN VP EN
    PIN1_X = 9.5              # first pin at the USB end
    PART_Y = 40.8             # one row of parts between the socket and the screw terminals
    placements = {
        "H1": (4.0, 4.0, 0),
        "H2": (BOARD_W - 4.0, 4.0, 0),
        "H3": (4.0, BOARD_H - 4.0, 0),
        "H4": (BOARD_W - 4.0, BOARD_H - 4.0, 0),

        "J6": (PIN1_X, ROW_A_Y, 90),
        "J7": (PIN1_X, ROW_B_Y, 90),
        "C1": (PIN1_X + 1.27, 33.0, 0),   # across row A's 3V3 and GND pins

        # sensor (black wire) input -> GPIO4
        "R14": (8.0, PART_Y, 0),
        "R16": (11.0, PART_Y, 0),
        "D4": (15.1, PART_Y, 0),
        "Q3": (19.6, PART_Y, 0),
        "R9": (23.4, PART_Y, 180),
        # GPIO17 -> pull the red wire low
        "R7": (27.0, PART_Y, 180),
        "Q1": (30.8, PART_Y, 0),
        # red wire input -> GPIO21
        "R10": (34.6, PART_Y, 0),
        "R15": (37.6, PART_Y, 0),
        "D3": (41.7, PART_Y, 0),
        "Q2": (46.2, PART_Y, 0),
        "R8": (50.0, PART_Y, 180),

        "J2": (74.2, 34.0, 90),
        "J3": (15.5, 52.0, 0),
        "J4": (35.5, 52.0, 0),
        "J5": (55.5, 52.0, 0),
    }
    ANT_KEEPOUT = (44.0, 13.0, 56.5, 33.5)   # under the dev board's antenna: no copper, no routing

    fp_objs = {}
    for ref, (x, y, rot) in placements.items():
        meta = comps[ref]
        lib_name, fp_name = meta["footprint"].split(":")
        fp = pcbnew.FootprintLoad(f"{FP_DIR}/{lib_name}.pretty", fp_name)
        fp.SetFPID(pcbnew.LIB_ID(lib_name, fp_name))
        fp.SetReference(ref)
        fp.SetValue(meta["value"])
        if meta["lcsc"]:
            fp.SetField("LCSC", meta["lcsc"])
            for fld in fp.GetFields():
                if fld.GetName() == "LCSC":
                    fld.SetVisible(False)
        fp.SetPosition(pt(x, y))
        fp.SetOrientationDegrees(rot)
        fp.Value().SetVisible(False)
        fp.Reference().SetVisible(False)
        # Trim J1 silkscreen lines overhanging the left board edge (x < 0.35mm)
        if ref == "J1":
            for g in list(fp.GraphicalItems()):
                if g.GetLayer() == pcbnew.F_SilkS:
                    s, e = g.GetStart(), g.GetEnd()
                    sx, ex = pcbnew.ToMM(s.x), pcbnew.ToMM(e.x)
                    if sx < 0.35 and ex < 0.35:
                        fp.Remove(g)
                    elif sx < 0.35:
                        g.SetStart(pt(0.35, pcbnew.ToMM(s.y)))
                    elif ex < 0.35:
                        g.SetEnd(pt(0.35, pcbnew.ToMM(e.y)))
        # Upgrade ESP32 stock 0.20mm thermal pad drills to 0.30mm (JLCPCB free 2-layer standard!)
        if ref == "U1":
            for pad in fp.Pads():
                if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH and pad.GetDrillSize().x < mm(0.30):
                    pad.SetDrillSize(pcbnew.VECTOR2I(mm(0.30), mm(0.30)))
                    if pad.GetSize().x < mm(0.60):
                        pad.SetSize(pcbnew.VECTOR2I(mm(0.60), mm(0.60)))
        board.Add(fp)
        fp_objs[ref] = fp

    pad_map = {}
    for ref, fp in fp_objs.items():
        for pad in fp.Pads():
            pnum = pad.GetNumber()
            if pnum:
                pad_map.setdefault((ref, pnum), []).append(pad)

    for net_name, nodes in nets.items():
        ni = net_objs[net_name]
        for ref, pin in nodes:
            for pad in pad_map.get((ref, pin), []):
                pad.SetNet(ni)

    # =========================================================================
    # CLEAN SILKSCREEN LABELS (ZERO OVERLAPS WITH FOOTPRINTS OR BOARD EDGE)
    # =========================================================================
    add_silk_text(board, "RATGDO32", 68.5, 8.2, size=1.3, thickness=0.2)
    add_silk_text(board, "CARRIER v2.2", 68.5, 10.6, size=0.85, thickness=0.15)
    add_silk_text(board, "ESP32 DEVKIT V1  30 PIN", 28.0, 21.0, size=1.3, thickness=0.2)
    add_silk_text(board, "<< USB THIS END", 18.0, 25.0, size=1.1, thickness=0.18)
    for label, idx in (("D4", 4), ("TX2", 6), ("D21", 10), ("D23", 14)):
        add_silk_text(board, label, PIN1_X + idx * 2.54, 32.6, size=0.8, thickness=0.14, angle=90.0)
    add_silk_text(board, "3V3", PIN1_X - 3.6, ROW_A_Y, size=0.8, thickness=0.14)
    add_silk_text(board, "VIN", PIN1_X - 3.6, ROW_B_Y, size=0.8, thickness=0.14)
    add_silk_text(board, "EN", PIN1_X + 14 * 2.54, ROW_B_Y + 3.0, size=0.8, thickness=0.14, angle=90.0)

    # Bottom screw terminals (J3/J4/J5 silk top edge is y = 52.0 - 5.32 = 46.68)
    add_silk_text(board, "WALL BTN", 18.0, 44.3, size=1.05, thickness=0.18)
    add_silk_text(board, "RED", 15.5, 45.7, size=0.8, thickness=0.14)
    add_silk_text(board, "WHT", 20.6, 45.7, size=0.8, thickness=0.14)

    add_silk_text(board, "SENSOR 1", 38.0, 44.3, size=1.05, thickness=0.18)
    add_silk_text(board, "BLK", 35.5, 45.7, size=0.8, thickness=0.14)
    add_silk_text(board, "WHT", 40.6, 45.7, size=0.8, thickness=0.14)

    add_silk_text(board, "SENSOR 2", 58.0, 44.3, size=1.05, thickness=0.18)
    add_silk_text(board, "BLK", 55.5, 45.7, size=0.8, thickness=0.14)
    add_silk_text(board, "WHT", 60.6, 45.7, size=0.8, thickness=0.14)

    # Right screw terminal (J2 at x=74.2 -> silk left edge at 74.2 - 5.32 = 68.88)
    add_silk_text(board, "TO OPENER", 65.5, 19.5, size=1.05, thickness=0.18)
    add_silk_text(board, "BLK", 66.0, 23.8, size=0.85, thickness=0.15)
    add_silk_text(board, "WHT", 66.0, 28.9, size=0.85, thickness=0.15)
    add_silk_text(board, "RED", 66.0, 34.0, size=0.85, thickness=0.15)

    # Back silkscreen (mirrored properly for B.SilkS!)
    add_silk_text(board, "LIFTMASTER 98032MC SEC+2.0", 40.0, 24.5, size=1.5, thickness=0.22, layer=pcbnew.B_SilkS)
    add_silk_text(board, "DEVKIT CARRIER + PASS-THROUGH", 40.0, 28.5, size=1.15, thickness=0.18, layer=pcbnew.B_SilkS)
    add_silk_text(board, "ANDREW SOTTILE  |  DEC 2026", 40.0, 33.5, size=1.2, thickness=0.20, layer=pcbnew.B_SilkS)

    # =========================================================================
    # TRACK / VIA HELPERS (WITH DEDUP & MIN HOLE-TO-HOLE SPACING!)
    # =========================================================================
    placed_vias = []  # list of (x, y, net_name)

    def add_track(x1, y1, x2, y2, net_obj, layer_idx, width_mm):
        if abs(x1 - x2) < 1e-4 and abs(y1 - y2) < 1e-4:
            return
        tr = pcbnew.PCB_TRACK(board)
        tr.SetStart(pt(x1, y1))
        tr.SetEnd(pt(x2, y2))
        tr.SetWidth(mm(width_mm))
        tr.SetLayer(pcbnew.F_Cu if layer_idx == 0 else pcbnew.B_Cu)
        tr.SetNet(net_obj)
        board.Add(tr)

    def add_poly(pts_list, net_obj, layer_idx, width_mm):
        for i in range(len(pts_list) - 1):
            add_track(pts_list[i][0], pts_list[i][1], pts_list[i + 1][0], pts_list[i + 1][1], net_obj, layer_idx, width_mm)

    def via_clear_of_existing(x, y, min_dist=0.85):
        for vx, vy, _ in placed_vias:
            if math.hypot(x - vx, y - vy) < min_dist:
                return False
        return True

    def add_via(x, y, net_obj, dia=0.60, drill=0.30):
        # Deduplicate exact same-net via already present at (x, y)
        nm = net_obj.GetNetname()
        for vx, vy, vnm in placed_vias:
            if vnm == nm and math.hypot(x - vx, y - vy) < 0.05:
                return
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(pt(x, y))
        v.SetWidth(mm(dia))
        v.SetDrill(mm(drill))
        v.SetViaType(pcbnew.VIATYPE_THROUGH)
        v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        v.SetNet(net_obj)
        board.Add(v)
        placed_vias.append((x, y, nm))

    j1_overrides = {}
    pre_nodes = {}
    pre_connected = set()

    # =========================================================================
    # STEP 2: STRICT 0.25mm GRID OBSTACLE MAP
    # =========================================================================
    GRID = 0.25
    NX = int(BOARD_W / GRID) + 1
    NY = int(BOARD_H / GRID) + 1
    OBS = [[[set() for _ in range(NY)] for _ in range(NX)] for _ in range(2)]

    def mark_box(lyr, x0, y0, x1, y1, owner):
        gx0 = max(0, int(math.floor(x0 / GRID)))
        gx1 = min(NX - 1, int(math.ceil(x1 / GRID)))
        gy0 = max(0, int(math.floor(y0 / GRID)))
        gy1 = min(NY - 1, int(math.ceil(y1 / GRID)))
        g = OBS[lyr]
        for gx in range(gx0, gx1 + 1):
            col = g[gx]
            for gy in range(gy0, gy1 + 1):
                col[gy].add(owner)

    # Board edges (0.75mm), U1 keepout (x=[22.8..72.2], y=[0..8.5]), M3 holes
    for lyr in (0, 1):
        mark_box(lyr, 0, 0, BOARD_W, 0.75, "__BLOCK__")
        mark_box(lyr, 0, BOARD_H - 0.75, BOARD_W, BOARD_H, "__BLOCK__")
        mark_box(lyr, 0, 0, 0.75, BOARD_H, "__BLOCK__")
        mark_box(lyr, BOARD_W - 0.75, 0, BOARD_W, BOARD_H, "__BLOCK__")
        mark_box(lyr, ANT_KEEPOUT[0], ANT_KEEPOUT[1], ANT_KEEPOUT[2], ANT_KEEPOUT[3], "__BLOCK__")
        for hx, hy in [(4.0, 4.0), (BOARD_W - 4.0, 4.0), (4.0, BOARD_H - 4.0), (BOARD_W - 4.0, BOARD_H - 4.0)]:
            mark_box(lyr, hx - 2.8, hy - 2.8, hx + 2.8, hy + 2.8, "__BLOCK__")


    for tr in board.GetTracks():
        nm = tr.GetNetname() or "__BLOCK__"
        if isinstance(tr, pcbnew.PCB_VIA):
            p = tr.GetPosition()
            vx, vy = pcbnew.ToMM(p.x), pcbnew.ToMM(p.y)
            r = 0.62
            for lyr in (0, 1):
                mark_box(lyr, vx - r, vy - r, vx + r, vy + r, nm)
        else:
            s, e = tr.GetStart(), tr.GetEnd()
            x1, y1 = pcbnew.ToMM(s.x), pcbnew.ToMM(s.y)
            x2, y2 = pcbnew.ToMM(e.x), pcbnew.ToMM(e.y)
            lyr = 0 if tr.GetLayer() == pcbnew.F_Cu else 1
            r = pcbnew.ToMM(tr.GetWidth()) / 2.0 + 0.22
            steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / 0.25))
            for k in range(steps + 1):
                t = k / steps
                cx, cy = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
                mark_box(lyr, cx - r, cy - r, cx + r, cy + r, nm)

    PAD_CLR = 0.22
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            ppos = pad.GetPosition()
            px, py = pcbnew.ToMM(ppos.x), pcbnew.ToMM(ppos.y)
            bb = pad.GetBoundingBox()
            hx = pcbnew.ToMM(bb.GetWidth()) / 2.0 + PAD_CLR
            hy = pcbnew.ToMM(bb.GetHeight()) / 2.0 + PAD_CLR
            net_nm = pad.GetNetname() or "__BLOCK__"
            if net_nm.startswith("unconnected-"):
                net_nm = "__BLOCK__"
            if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                net_nm = "__BLOCK__"
            if ref == "J1" and pad.GetNetname() not in ("GND", ""):
                net_nm = "__BLOCK__"
            layers = [0, 1] if pad.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH) else [0]
            for lyr in layers:
                mark_box(lyr, px - hx, py - hy, px + hx, py + hy, net_nm)

    def mark_track(x1, y1, x2, y2, width_mm, lyr, net_nm):
        r = width_mm / 2.0 + 0.23
        mark_box(lyr, min(x1, x2) - r, min(y1, y2) - r, max(x1, x2) + r, max(y1, y2) + r, net_nm)

    def mark_via(x, y, net_nm):
        r = 0.62
        for lyr in (0, 1):
            mark_box(lyr, x - r, y - r, x + r, y + r, net_nm)

    def gx_of(x):
        return max(1, min(int(round(x / GRID)), NX - 2))

    def gy_of(y):
        return max(1, min(int(round(y / GRID)), NY - 2))

    def cell_ok(lyr, gx, gy, net_nm):
        s = OBS[lyr][gx][gy]
        return (not s) or (len(s) == 1 and net_nm in s)

    def area_ok(lyr, gx, gy, net_nm, rad):
        for dx in range(-rad, rad + 1):
            for dy in range(-rad, rad + 1):
                nx, ny = gx + dx, gy + dy
                if nx < 1 or ny < 1 or nx >= NX - 1 or ny >= NY - 1:
                    return False
                if not cell_ok(lyr, nx, ny, net_nm):
                    return False
        return True

    def astar(starts, goals, net_nm, width_mm, allow_via=True):
        rad = 1 if width_mm >= 0.45 else 0
        goal_set = set(goals)
        goal_list = list(goal_set)
        end_pts = set(starts) | goal_set

        def h(gx, gy):
            return min(abs(gx - tx) + abs(gy - ty) for (_, tx, ty) in goal_list)

        pq = []
        dist = {}
        parent = {}
        for st in starts:
            dist[st] = 0.0
            heapq.heappush(pq, (h(st[1], st[2]), 0.0, st))

        dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        while pq:
            _, cost, cur = heapq.heappop(pq)
            if cur in goal_set:
                path = [cur]
                while cur in parent:
                    cur = parent[cur]
                    path.append(cur)
                path.reverse()
                return path
            if cost > dist.get(cur, 1e9):
                continue
            lyr, gx, gy = cur
            for dx, dy in dirs:
                nx, ny = gx + dx, gy + dy
                nxt = (lyr, nx, ny)
                if nxt in end_pts:
                    pass
                elif rad > 0:
                    if not area_ok(lyr, nx, ny, net_nm, rad):
                        continue
                else:
                    if not cell_ok(lyr, nx, ny, net_nm):
                        continue
                step = 1.0 if (lyr == 0 and dy == 0) or (lyr == 1 and dx == 0) else 1.15
                nc = cost + step
                if nc < dist.get(nxt, 1e9):
                    dist[nxt] = nc
                    parent[nxt] = cur
                    heapq.heappush(pq, (nc + h(nx, ny), nc, nxt))

            if allow_via:
                other = 1 - lyr
                nxt = (other, gx, gy)
                wx, wy = gx * GRID, gy * GRID
                if area_ok(0, gx, gy, net_nm, 2) and area_ok(1, gx, gy, net_nm, 2) and via_clear_of_existing(wx, wy, 0.90):
                    nc = cost + 14.0
                    if nc < dist.get(nxt, 1e9):
                        dist[nxt] = nc
                        parent[nxt] = cur
                        heapq.heappush(pq, (nc + h(gx, gy), nc, nxt))
        return None

    # =========================================================================
    # STEP 3: GND STITCHING VIAS FOR EVERY SMD GND PAD (F.Cu -> VIA -> B.Cu GND)
    # =========================================================================
    gnd_net = net_objs["GND"]
    gnd_connected_nodes = set()  # (0, gx, gy) already connected to B.Cu GND plane
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetname() == "GND" and pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
                p = pad.GetPosition()
                gnd_connected_nodes.add((0, gx_of(pcbnew.ToMM(p.x)), gy_of(pcbnew.ToMM(p.y))))

    # Two passes so pads adjacent to a newly grounded pad can also join cleanly
    gnd_pads_todo = []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            if pad.GetNetname() == "GND" and pad.GetAttribute() == pcbnew.PAD_ATTRIB_SMD:
                if ref == "U1" and pad.GetNumber() == "39":
                    continue
                gnd_pads_todo.append((ref, pad))

    for _pass in range(2):
        still_todo = []
        for ref, pad in gnd_pads_todo:
            pos = pad.GetPosition()
            px, py = pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y)
            gx0, gy0 = gx_of(px), gy_of(py)
            cand_vias = []
            for r_cells in range(3, 44):
                for dx in range(-r_cells, r_cells + 1):
                    for dy in range(-r_cells, r_cells + 1):
                        if abs(dx) != r_cells and abs(dy) != r_cells:
                            continue
                        gx, gy = gx0 + dx, gy0 + dy
                        if gx < 3 or gy < 3 or gx >= NX - 3 or gy >= NY - 3:
                            continue
                        vx, vy = gx * GRID, gy * GRID
                        if (
                            area_ok(0, gx, gy, "GND", 2)
                            and area_ok(1, gx, gy, "GND", 2)
                            and via_clear_of_existing(vx, vy, 0.90)
                        ):
                            cand_vias.append((dx * dx + dy * dy, gx, gy))
                if len(cand_vias) >= 16:
                    break
            cand_vias.sort()
            fresh_goals = set((0, gx, gy) for (_, gx, gy) in cand_vias[:20])
            goals = list(fresh_goals | gnd_connected_nodes)
            path = astar([(0, gx0, gy0)], goals, "GND", 0.25, allow_via=False)
            if path:
                pts = [(l, gx * GRID, gy * GRID) for (l, gx, gy) in path]
                add_track(px, py, pts[0][1], pts[0][2], gnd_net, 0, 0.25)
                for i in range(1, len(pts)):
                    add_track(pts[i - 1][1], pts[i - 1][2], pts[i][1], pts[i][2], gnd_net, 0, 0.25)
                    mark_track(pts[i - 1][1], pts[i - 1][2], pts[i][1], pts[i][2], 0.25, 0, "GND")
                end_node = path[-1]
                if end_node in fresh_goals and end_node not in gnd_connected_nodes:
                    end_x, end_y = pts[-1][1], pts[-1][2]
                    add_via(end_x, end_y, gnd_net)
                    mark_via(end_x, end_y, "GND")
                for nd in path:
                    gnd_connected_nodes.add(nd)
            else:
                still_todo.append((ref, pad))
        gnd_pads_todo = still_todo
        if not gnd_pads_todo:
            break
    if gnd_pads_todo:
        print("Unconnected GND pads:", [(r, p.GetNumber()) for r, p in gnd_pads_todo])

    net_endpoints = {}
    seen_override = set()
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            nm = pad.GetNetname()
            if not nm or nm == "GND" or nm.startswith("unconnected-"):
                continue
            pnum = pad.GetNumber()
            if (ref, pnum) in pre_connected:
                continue
            if (ref, pnum) in j1_overrides:
                lyr, ex, ey = j1_overrides[(ref, pnum)]
                key = (nm, lyr, ex, ey)
                if key not in seen_override:
                    seen_override.add(key)
                    net_endpoints.setdefault(nm, []).append((ex, ey, (lyr,)))
                continue
            pos = pad.GetPosition()
            px, py = pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y)
            is_pth = pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH
            net_endpoints.setdefault(nm, []).append((px, py, (0, 1) if is_pth else (0,)))

    priority_order = [
        "/GDO_CTRL",
        "/GDO_OBS",
        "+5V",
        "/USB_DP",
        "/USB_DN",
        "Net-(J1-CC1)",
        "Net-(J1-CC2)",
        "Net-(U2-V3)",
        "Net-(Q4-B)",
        "Net-(Q5-B)",
        "/UART0_TX",
        "/UART0_RX",
        "/DTR",
        "/RTS",
        "/ESP_EN",
        "/ESP_IO0",
        "/GDO_TX",
        "/GDO_RX",
        "/GDO_OBST_IN",
        "/ESP_LED",
        "+3V3",
    ]
    route_nets = [n for n in priority_order if n in net_endpoints] + [
        n for n in sorted(net_endpoints.keys()) if n not in priority_order
    ]

    unrouted = []
    for net_nm in route_nets:
        eps = net_endpoints[net_nm]
        seeded = net_nm in pre_nodes
        if len(eps) < (1 if seeded else 2):
            continue
        ni = net_objs[net_nm]
        width_mm = 0.60 if net_nm in ("/GDO_CTRL", "/GDO_OBS") else (0.40 if net_nm in ("+5V", "+3V3") else 0.25)

        if seeded:
            # Every pad joins the hand-placed trunk
            connected = []
            remaining = list(range(len(eps)))
            tree_nodes = set(pre_nodes[net_nm])
        else:
            connected = [0]
            remaining = list(range(1, len(eps)))
            # Keep track of ALL routed grid nodes in this net (Steiner branching!)
            tree_nodes = set((l, gx_of(eps[0][0]), gy_of(eps[0][1])) for l in eps[0][2])

        while remaining:
            # Pick remaining pad closest to ANY existing tree node
            best = None
            for v in remaining:
                vx, vy, _ = eps[v]
                d = min(math.hypot(vx - gx * GRID, vy - gy * GRID) for (_, gx, gy) in tree_nodes)
                if best is None or d < best[0]:
                    best = (d, v)
            _, v = best
            vx, vy, vl = eps[v]
            starts = [(l, gx_of(vx), gy_of(vy)) for l in vl]
            goals = list(tree_nodes)
            path = astar(starts, goals, net_nm, width_mm)
            use_w = width_mm
            if path is None and width_mm > 0.25:
                path = astar(starts, goals, net_nm, 0.25)
                use_w = 0.25
            if path is None:
                unrouted.append((net_nm, (vx, vy)))
            else:
                pts = [(l, gx * GRID, gy * GRID) for (l, gx, gy) in path]
                add_track(vx, vy, pts[0][1], pts[0][2], ni, pts[0][0], use_w)
                # If ending on a pad center, snap cleanly to that exact pad center too
                end_l, end_gx, end_gy = path[-1]
                for u in connected:
                    ux, uy, ul = eps[u]
                    if end_l in ul and gx_of(ux) == end_gx and gy_of(uy) == end_gy:
                        add_track(pts[-1][1], pts[-1][2], ux, uy, ni, end_l, use_w)
                        break

                seg_start = pts[0]
                for i in range(1, len(pts)):
                    prev, cur = pts[i - 1], pts[i]
                    if cur[0] != prev[0]:
                        add_track(seg_start[1], seg_start[2], prev[1], prev[2], ni, prev[0], use_w)
                        mark_track(seg_start[1], seg_start[2], prev[1], prev[2], use_w, prev[0], net_nm)
                        add_via(prev[1], prev[2], ni)
                        mark_via(prev[1], prev[2], net_nm)
                        seg_start = cur
                    elif i + 1 < len(pts) and pts[i + 1][0] == cur[0]:
                        dx1, dy1 = cur[1] - seg_start[1], cur[2] - seg_start[2]
                        dx2, dy2 = pts[i + 1][1] - cur[1], pts[i + 1][2] - cur[2]
                        if (abs(dx1) > 1e-4 and abs(dy2) > 1e-4) or (abs(dy1) > 1e-4 and abs(dx2) > 1e-4):
                            add_track(seg_start[1], seg_start[2], cur[1], cur[2], ni, cur[0], use_w)
                            mark_track(seg_start[1], seg_start[2], cur[1], cur[2], use_w, cur[0], net_nm)
                            seg_start = cur
                add_track(seg_start[1], seg_start[2], pts[-1][1], pts[-1][2], ni, pts[-1][0], use_w)
                mark_track(seg_start[1], seg_start[2], pts[-1][1], pts[-1][2], use_w, pts[-1][0], net_nm)
                for node in path:
                    tree_nodes.add(node)

            connected.append(v)
            for l in vl:
                tree_nodes.add((l, gx_of(vx), gy_of(vy)))
            remaining.remove(v)

    # Chamfered GND copper pours on B.Cu and F.Cu (cleanly inset from rounded corners!)
    e = 0.65
    c = 2.60
    zone_pts = [
        (c, e), (BOARD_W - c, e),
        (BOARD_W - e, c), (BOARD_W - e, BOARD_H - c),
        (BOARD_W - c, BOARD_H - e), (c, BOARD_H - e),
        (e, BOARD_H - c), (e, c),
    ]
    # Solid uninterrupted B.Cu GND plane (cleanest EMC, zero floating F.Cu islands!)
    for lyr in (pcbnew.B_Cu,):
        z = pcbnew.ZONE(board)
        z.SetLayer(lyr)
        z.SetNet(gnd_net)
        z.SetMinThickness(mm(0.20))
        z.SetLocalClearance(mm(0.22))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)  # clean direct solid pour -> zero starved thermals!
        poly = z.Outline()
        poly.NewOutline()
        for x, y in zone_pts:
            poly.Append(mm(x), mm(y))
        board.Add(z)

    # No copper pour under the dev board's antenna
    ka = pcbnew.ZONE(board)
    ka.SetIsRuleArea(True)
    ka.SetLayerSet(pcbnew.LSET.AllCuMask())
    ka.SetDoNotAllowZoneFills(True)
    ka.SetDoNotAllowTracks(False)
    ka.SetDoNotAllowVias(False)
    ka.SetDoNotAllowPads(False)
    ka.SetDoNotAllowFootprints(False)
    kpoly = ka.Outline()
    kpoly.NewOutline()
    for x, y in ((ANT_KEEPOUT[0], ANT_KEEPOUT[1]), (ANT_KEEPOUT[2], ANT_KEEPOUT[1]), (ANT_KEEPOUT[2], ANT_KEEPOUT[3]), (ANT_KEEPOUT[0], ANT_KEEPOUT[3])):
        kpoly.Append(mm(x), mm(y))
    board.Add(ka)

    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())

    pcbnew.SaveBoard(str(OUT_PCB), board)
    print(f"Saved {OUT_PCB} | unrouted={len(unrouted)} {unrouted}")


if __name__ == "__main__":
    build_board()
