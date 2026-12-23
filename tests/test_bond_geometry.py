"""The .glb/.usda files must draw the same bonds as the Blender script and
the preview, and the script must give every atom its own color.

The generated script is executed here with small stand-ins for bpy and
mathutils, so these tests check what it builds and not only its text.
"""

import math
import re
import sys
import types
from unittest.mock import MagicMock

import pytest

from conftest import FakeMol, make_benzene_like

from blender_export_pro import blender_codegen as bc
from blender_export_pro import mesh_export as me
from blender_export_pro.style_config import StyleConfig


class Vector(tuple):
    """The part of mathutils.Vector that the generated script uses."""

    x = property(lambda self: self[0])
    y = property(lambda self: self[1])
    z = property(lambda self: self[2])
    length = property(lambda self: math.sqrt(sum(c * c for c in self)))

    def __add__(self, other):
        return Vector(a + b for a, b in zip(self, other))

    def __sub__(self, other):
        return Vector(a - b for a, b in zip(self, other))

    def __mul__(self, factor):
        return Vector(a * factor for a in self)

    def __truediv__(self, factor):
        return Vector(a / factor for a in self)

    def dot(self, other):
        return sum(a * b for a, b in zip(self, other))

    def cross(self, other):
        return Vector(me._cross(self, other))

    def normalized(self):
        return self / self.length


class _Materials(dict):
    def new(self, name):
        node = types.SimpleNamespace(
            type="BSDF_PRINCIPLED",
            inputs={"Base Color": types.SimpleNamespace(default_value=None)})
        self[name] = types.SimpleNamespace(
            name=name, node_tree=types.SimpleNamespace(nodes=[node]))
        return self[name]


def _run_script(monkeypatch, script):
    """Namespace of the generated script, without running its main()."""
    bpy = MagicMock()
    bpy.data.materials = _Materials()
    mathutils = types.ModuleType("mathutils")
    mathutils.Vector = Vector
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.setitem(sys.modules, "mathutils", mathutils)
    assert script.endswith("\nmain()\n")
    namespace = {"__name__": "generated"}
    exec(compile(script[:-len("main()\n")], "<generated>", "exec"), namespace)
    return namespace


def _script_cylinders(monkeypatch, mol, cfg, selected=None):
    ns = _run_script(
        monkeypatch, bc.generate_script_from_mol(mol, cfg, selected))
    drawn = []
    ns["create_bond_segment"] = (
        lambda coll, name, start, end, radius, color, gradient_to=None:
        drawn.append((tuple(start), tuple(end), radius, tuple(color))))
    for idx, rec in enumerate(ns["BONDS"]):
        if rec["visible"]:
            ns["create_bond"](None, idx, rec)
    return drawn


def _preview_cylinders(monkeypatch, mol, cfg):
    np = pytest.importorskip("numpy")
    from blender_export_pro import preview_style

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np)
    # the smooth gradient is one cylinder with vertex colors: compare slices
    monkeypatch.setattr(preview_style, "_add_smooth_gradient_bond",
                        lambda *_a: False)
    preview_style.set_highlighted_ring(None)
    main_window = MagicMock()
    preview_style.draw_preview_style(main_window, mol, cfg)
    colors = [c.kwargs["color"] for c in
              main_window.view_3d_manager.plotter.add_mesh.call_args_list
              if c.kwargs["name"].startswith("bep_bond_")]
    drawn = []
    calls = preview_style.pv.Cylinder.call_args_list
    assert len(calls) == len(colors)
    for call, color in zip(calls, colors):
        kw = call.kwargs
        half = np.asarray(kw["direction"]) * kw["height"] / 2.0
        drawn.append((tuple(kw["center"] - half), tuple(kw["center"] + half),
                      kw["radius"], tuple(color)))
    return drawn


def _mesh_cylinders(monkeypatch, tmp_path, name, mol, cfg, selected=None):
    """Every bond cylinder that a real export call writes to a file."""
    drawn = []
    real = me.bond_cylinders

    def recording(*args):
        cylinders = real(*args)
        drawn.extend(cylinders)
        return cylinders

    monkeypatch.setattr(me, "bond_cylinders", recording)
    me.export_mesh_file(mol, cfg, str(tmp_path / name), selected)
    monkeypatch.setattr(me, "bond_cylinders", real)
    return drawn


def _assert_same(found, expected):
    assert len(found) == len(expected)

    def flat(cylinder):
        start, end, radius, color = cylinder
        return [float(v) for v in (*start, *end, radius, *color)]

    # pair by position, not by sorting: rounding noise would swap neighbours
    rest = [flat(cylinder) for cylinder in found]
    for wanted in map(flat, expected):
        match = min(rest, key=lambda c: sum(abs(p - q)
                                            for p, q in zip(c, wanted)))
        assert match == pytest.approx(wanted, abs=2e-4)
        rest.remove(match)


def _mixed_mol():
    """Double, triple and single bonds, along Z and at an angle, and an
    aromatic ring that does not lie in a coordinate plane."""
    ring = make_benzene_like()
    symbols = list(ring._symbols)
    coords = [(x + 6.0, y * 0.8, y * 0.6 + 0.1 * x)
              for x, y, _z in ring._conf._coords]
    bonds = [(b._i, b._j, b._order) for b in ring._bonds]
    base = len(symbols)
    symbols += ["C", "O", "N", "C"]
    coords += [(0.0, 0.0, 0.0), (0.0, 0.0, 1.21),
               (1.0, 0.7, -0.4), (2.0, 1.4, -0.8)]
    bonds += [(base, base + 1, 2.0), (base, base + 2, 1.0),
              (base + 2, base + 3, 3.0)]
    return FakeMol(symbols, coords, bonds, rings=ring._rings,
                   aromatic=range(6))


@pytest.mark.parametrize("options, lines", [
    ({}, 6 * 2 + 1 + 2 + 1 + 3),
    ({"aromatic_bond_style": "single"}, 6 + 1 + 2 + 1 + 3),
    ({"aromatic_bond_style": "dashed"}, 6 * (1 + bc.DASH_COUNT) + 1 + 2 + 1 + 3),
    ({"show_multiple_bonds": False}, 6 + 1 + 3),
    ({"multi_bond_offset": 0.3, "multi_bond_scale": 0.4, "bond_radius": 0.2},
     6 * 2 + 1 + 2 + 1 + 3),
])
def test_bonds_are_the_same_in_every_renderer(monkeypatch, tmp_path,
                                              options, lines):
    cfg = StyleConfig(**options)
    mol = _mixed_mol()
    script = _script_cylinders(monkeypatch, mol, cfg)
    assert len(script) == lines
    _assert_same(_preview_cylinders(monkeypatch, mol, cfg), script)
    for name in ("mol.glb", "mol.usda"):
        _assert_same(
            _mesh_cylinders(monkeypatch, tmp_path, name, mol, cfg), script)


@pytest.mark.parametrize("options, lines", [
    # half of the ring (its dashes have no ring to point into), C=O, C-N
    ({"aromatic_bond_style": "dashed"}, 2 * (1 + bc.DASH_COUNT) + 2 + 1),
    # hidden bonds are named by the atom numbers of the whole molecule
    ({"bond_hidden": {"7-8": True, "1-2": True}}, 2 + 1),
    ({"atom_hidden": {"8": True}}, 2 * 2 + 1),
    ({"hide_all_bonds": True}, 0),
    ({"bond_style": "curve"}, 2 * 2 + 2 + 1),
])
def test_selected_atoms_give_the_same_bonds_in_models_and_script(
        monkeypatch, tmp_path, options, lines):
    cfg = StyleConfig(**options)
    mol = _mixed_mol()
    selected = [1, 2, 3, 7, 8, 9]
    script = _script_cylinders(monkeypatch, mol, cfg, selected)
    assert len(script) == lines
    for name in ("mol.glb", "mol.usda"):
        _assert_same(_mesh_cylinders(
            monkeypatch, tmp_path, name, mol, cfg, selected), script)


@pytest.mark.parametrize("mode", ["split", "gradient", "single"])
@pytest.mark.parametrize("aromatic", ["double", "dashed"])
def test_bond_colors_match_the_preview(monkeypatch, tmp_path, mode, aromatic):
    cfg = StyleConfig(bond_color_mode=mode, aromatic_bond_style=aromatic,
                      atom_color_overrides={"0": "#FF0000", "3": "#00FF00"})
    mol = _mixed_mol()
    _assert_same(
        _mesh_cylinders(monkeypatch, tmp_path, "mol.glb", mol, cfg),
        _preview_cylinders(monkeypatch, mol, cfg))


def _usda_cylinders(text):
    """[(x, y, z, radius)] of every bond prim."""
    return [tuple(float(v) for v in (*m.group(2).split(","), m.group(1)))
            for m in re.finditer(
                r'def Cylinder "Bond_.*?radius = (\S+).*?translate = \((.*?)\)',
                text, re.S)]


def test_carbonyl_is_two_cylinders_in_usda_and_glb():
    atoms = [("C", (0.0, 0.0, 0.0)), ("O", (1.2, 0.0, 0.0))]
    bonds = [(0, 1, 2, False)]
    cfg = StyleConfig(bond_radius=0.1, multi_bond_offset=0.2,
                      multi_bond_scale=0.5)
    found = sorted(_usda_cylinders(me.build_usda(atoms, bonds, cfg)))
    assert found == [pytest.approx((0.6, -0.1, 0.0, 0.05)),
                     pytest.approx((0.6, 0.1, 0.0, 0.05))]

    def bond_group(order):
        color = bc.resolve_bond_color(cfg, bc.resolve_atom_color(cfg, "C"),
                                      bc.resolve_atom_color(cfg, "O"))
        groups = me.build_color_groups(atoms, [(0, 1, order, False)], cfg)
        return groups["%.4f_%.4f_%.4f_1.0000" % tuple(color)][0].positions

    assert len(bond_group(2)) == 2 * len(bond_group(1))
    assert max(p[1] for p in bond_group(2)) == pytest.approx(0.15)


def test_usda_bond_names_are_unique():
    cfg = StyleConfig(aromatic_bond_style="dashed", bond_color_mode="split")
    atoms, bonds = me.extract_geometry(_mixed_mol())
    names = re.findall(r'def \w+ "(.*?)"', me.build_usda(atoms, bonds, cfg))
    assert len(names) == len(set(names))


def test_bond_of_zero_length_draws_nothing():
    atoms = [("C", (1.0, 1.0, 1.0)), ("C", (1.0, 1.0, 1.0))]
    assert bc.bond_cylinders(StyleConfig(), atoms, (0, 1, 2),
                             (0.0,) * 3, (0.0,) * 3) == []


# ------------------------------------------------- per-atom colors in Blender


def _atom_materials(monkeypatch, cfg):
    """[(material name, base color)] of each atom that the script builds."""
    ns = _run_script(
        monkeypatch, bc.generate_script_from_mol(make_benzene_like(), cfg))
    result = []
    for idx, rec in enumerate(ns["ATOMS"]):
        mat = ns["create_atom"](MagicMock(), idx, rec).data.materials.append \
            .call_args[0][0]
        base = mat.node_tree.nodes[0].inputs["Base Color"].default_value
        result.append((mat.name, base[:3]))
    return result


@pytest.mark.parametrize("colored", [0, 3])
def test_atom_color_stays_on_its_atom_in_the_script(monkeypatch, colored):
    cfg = StyleConfig(atom_color_overrides={str(colored): "#FF8800"})
    carbon = pytest.approx(bc.resolve_atom_color(cfg, "C"), abs=1e-3)
    orange = pytest.approx(bc.hex_to_rgb("#FF8800"), abs=1e-3)
    materials = _atom_materials(monkeypatch, cfg)
    for idx in range(6):
        assert materials[idx][1] == (orange if idx == colored else carbon)


def test_atoms_without_own_color_keep_the_element_material(monkeypatch):
    names = [name for name, _c in _atom_materials(monkeypatch, StyleConfig())]
    assert names == ["Mat_plastic_C"] * 6 + ["Mat_plastic_Cl"]
    assert "own_color': True" not in bc.generate_script_from_mol(
        make_benzene_like(), StyleConfig())
