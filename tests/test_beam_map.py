"""The beam map, its sim overlay, the optics layout and devices.toml agree.

Offline: reads the startup files only (no IOCs, no nbs-sim)."""

import tomllib
from pathlib import Path

from nbs_bl.beam_map import read_map_file

STARTUP = Path(__file__).resolve().parent.parent / "startup"


def _toml(name):
    with open(STARTUP / name, "rb") as f:
        return tomllib.load(f)


def _path_order():
    """Node names from the source down the single NEXAFS path."""
    nodes = _toml("beam_map.toml")["nodes"]
    down = {v["upstream"]: k for k, v in nodes.items() if "upstream" in v}
    (node,) = [k for k, v in nodes.items() if "upstream" not in v]
    order = [node]
    while node in down:
        node = down[node]
        order.append(node)
    assert len(order) == len(nodes), "the map is not a single path"
    return order


def test_map_parses():
    spec = read_map_file(str(STARTUP / "beam_map.toml"))
    assert "nexafs" in spec["nodes"]


def test_devices_sit_on_map_nodes():
    nodes = set(_toml("beam_map.toml")["nodes"])
    devices = _toml("devices.toml")
    bad = {k: v["_node"] for k, v in devices.items()
           if isinstance(v, dict) and "_node" in v and v["_node"] not in nodes}
    assert not bad


def test_overlay_nodes_exist():
    nodes = set(_toml("beam_map.toml")["nodes"])
    assert set(_toml("beam_map.sim.toml")["nodes"]) <= nodes


def test_optics_elements_follow_the_path():
    order = _path_order()
    optics = _toml("beam_optics.sim.toml")
    assert optics["source"]["node"] == order[0]
    els = optics["element"]
    assert all(e["node"] in order for e in els)
    # elements increase in s, and their nodes go down the path
    assert [e["s"] for e in els] == sorted(e["s"] for e in els)
    idx = [order.index(e["node"]) for e in els]
    assert idx == sorted(idx)


def test_optics_transmissions_feed_the_overlay():
    """Every optics node with a clipping element reports its transmission
    to the map, and the overlay lists only optics transmissions."""
    optics = _toml("beam_optics.sim.toml")
    overlay = _toml("beam_map.sim.toml")["nodes"]
    clipping = {e["node"] for e in optics["element"]
                if e["type"] in ("mirror", "slit", "aperture", "attenuator")}
    for node in clipping:
        assert overlay[node]["transmission"]["pv"] == f"NBS_OPTICS:{node}:Transmission"
    for node, phys in overlay.items():
        if "transmission" in phys:
            assert phys["transmission"]["pv"].startswith("NBS_OPTICS:")


def test_sim_loads_the_beam_map_device():
    bm = _toml("devices_sim.toml")["beam_map"]
    assert bm["map_file"] == "beam_map.toml"
    assert bm["endstation"] == "nexafs"


def _holds(cond, x):
    ops = {"eq": x.__eq__, "ne": x.__ne__, "lt": x.__lt__, "le": x.__le__,
           "gt": x.__gt__, "ge": x.__ge__}
    for op, v in cond.items():
        if op == "between":
            return v[0] <= x <= v[1]
        if op in ops:
            return ops[op](v)
    raise ValueError(cond)


def test_sim_diagnostics_start_out_of_the_beam():
    """The sim's starting motor positions don't block the map, and the
    screens' in positions do."""
    nodes = _toml("beam_map.toml")["nodes"]
    sim = _toml("sim_conf.toml")["devices"]
    for device, node, in_pos in [("dm7", "dm7", -10), ("dm8", "dm8", 30),
                                 ("fs6_y", "fs6", -10)]:
        cond = nodes[node]["blocked_when"]
        assert not _holds(cond, sim[device]["value"]), device
        assert _holds(cond, in_pos), device


def test_sim_beam_passes_the_fe_and_foe_slits():
    """The sim's FOE slits start open (sim_conf positions), and every slit
    blade the optics trace reads without a live PV sits open (top/outboard
    above 0, bottom/inboard below)."""
    assert "slits_foe" in _toml("devices.toml")
    assert "slits_foe" not in _toml("devices_sim.toml").get("_remove", [])
    start = _toml("sim_conf.toml")["devices"]["slits_foe"]["positions"]
    elements = {e["name"]: e for e in _toml("beam_optics.sim.toml")["element"]}
    for name in ("fe_slits", "foe_slits"):
        el = elements[name]
        for blade, sign in (("top", 1), ("outboard", 1), ("bottom", -1), ("inboard", -1)):
            spec = el[blade]
            open_at = spec["default"] if isinstance(spec, dict) else spec
            assert sign * open_at > 0, (name, blade)
            if name == "foe_slits":
                assert sign * start[blade] > 0, blade


AXIS = {"P": "pitch", "X": "x", "Y": "y", "R": "roll", "Yaw": "yaw"}


def test_sim_mirrors_start_at_the_optics_nominal():
    """sim_conf starts each hexapod at the aligned readbacks, and the optics
    layout takes the same values as nominal, so the sim beam starts on the
    design path."""
    devices = _toml("devices.toml")
    by_prefix = {d["prefix"]: k for k, d in devices.items()
                 if isinstance(d, dict) and d.get("_target", "").endswith("FMBHexapodMirror")}
    sim = _toml("sim_conf.toml")["devices"]
    checked = 0
    for el in _toml("beam_optics.sim.toml")["element"]:
        if el["type"] != "mirror":
            continue
        for key in ("pitch", "translation", "roll"):
            pv = el[key]["pv"]
            prefix, axis = pv.split("-Ax:")
            positions = sim[by_prefix[prefix]]["positions"]
            assert positions[AXIS[axis.split("}")[0]]] == el[key]["nominal"], pv
            checked += 1
    assert checked == 9


def test_optics_steer_each_mirror_with_its_grazing_angle_axis():
    """The layout's pitch is the grazing angle: FMB P (about vertical) on the
    horizontally deflecting M1 and M3C, FMB Yaw (about the lateral axis) on
    the upward-deflecting M4C; roll is FMB R on all three."""
    want = {"m1": ("P", "X"), "m3c": ("P", "X"), "m4c": ("Yaw", "Y")}
    for el in _toml("beam_optics.sim.toml")["element"]:
        if el["name"] in want:
            steer, normal = want.pop(el["name"])
            assert el["pitch"]["pv"].endswith(f"-Ax:{steer}}}Mtr_MON"), el["name"]
            assert el["translation"]["pv"].endswith(f"-Ax:{normal}}}Mtr_MON"), el["name"]
            assert el["roll"]["pv"].endswith("-Ax:R}Mtr_MON"), el["name"]
    assert not want
