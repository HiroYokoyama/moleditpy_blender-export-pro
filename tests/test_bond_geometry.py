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
    carbon = pytest.approx(
        bc.srgb_to_linear(bc.resolve_atom_color(cfg, "C")), abs=1e-3)
    orange = pytest.approx((1.0, 0.24620, 0.0), abs=1e-3)
    materials = _atom_materials(monkeypatch, cfg)
    for idx in range(6):
        assert materials[idx][1] == (orange if idx == colored else carbon)


def test_atoms_without_own_color_keep_the_element_material(monkeypatch):
    names = [name for name, _c in _atom_materials(monkeypatch, StyleConfig())]
    assert names == ["Mat_plastic_C"] * 6 + ["Mat_plastic_Cl"]
    assert "own_color': True" not in bc.generate_script_from_mol(
        make_benzene_like(), StyleConfig())


def test_tint_of_a_metal_is_not_converted_as_a_screen_color(monkeypatch):
    cfg = StyleConfig(material_preset="gold", element_colors={"C": "#FFFFFF"})
    base = _atom_materials(monkeypatch, cfg)[0][1]
    assert base == pytest.approx(
        bc.MATERIAL_PRESET_PARAMS["gold"]["tint"], abs=1e-3)


# ------------------------------------------------------ the scene it builds


def _two_atoms(z=0.0):
    return FakeMol(symbols=["C", "C"], coords=[(-1.0, 0.0, z), (1.0, 0.0, z)],
                   bonds=[(0, 1, 1)])


def _scene(monkeypatch, cfg, mol=None, engine="CYCLES", resolution=(1920, 1080)):
    """(namespace, {name: light object}, camera object or None)."""
    ns = _run_script(
        monkeypatch, bc.generate_script_from_mol(mol or _two_atoms(), cfg))
    bpy = ns["bpy"]
    render = bpy.context.scene.render
    render.engine = engine
    render.resolution_x, render.resolution_y = resolution
    bpy.data.lights.new.side_effect = (
        lambda name, type: types.SimpleNamespace(name=name, type=type))
    made = {}

    def new_object(name, data):
        made[name] = types.SimpleNamespace(
            name=name, data=data, location=None, rotation_euler=None)
        return made[name]

    bpy.data.objects.new.side_effect = new_object
    ns["Vector"].to_track_quat = lambda self, *axes: MagicMock()
    ns["setup_scene"](MagicMock())
    lights = {k: v for k, v in made.items() if k not in ("BEP_Camera",)}
    return ns, lights, made.get("BEP_Camera")


def test_scene_without_lights_still_has_camera_and_ground(monkeypatch):
    cfg = StyleConfig(scene_preset="none", add_camera=True, add_ground_plane=True)
    ns, lights, camera = _scene(monkeypatch, cfg)
    assert not lights and camera is not None
    assert ns["bpy"].ops.mesh.primitive_plane_add.called


def test_custom_lights_keep_camera_and_ground(monkeypatch):
    cfg = StyleConfig(use_custom_lights=True, custom_lights={"A": {}},
                      add_camera=True, add_ground_plane=True)
    ns, lights, camera = _scene(monkeypatch, cfg)
    assert list(lights) == ["A"] and camera is not None
    assert ns["bpy"].ops.mesh.primitive_plane_add.called


@pytest.mark.parametrize("engine, mode, ground", [
    ("BLENDER_EEVEE", "transparent", False), ("CYCLES", "transparent", True),
    ("BLENDER_EEVEE", "color", False), ("BLENDER_EEVEE", "preset", True),
])
def test_ground_does_not_hide_the_background(monkeypatch, engine, mode, ground):
    cfg = StyleConfig(background_mode=mode, add_ground_plane=True)
    ns = _scene(monkeypatch, cfg, engine=engine)[0]
    assert ns["bpy"].ops.mesh.primitive_plane_add.called is ground


def test_render_settings_come_before_the_scene():
    script = bc.generate_script_from_mol(_two_atoms(), StyleConfig())
    main = script[script.index("def main"):]
    assert main.index("setup_render()") < main.index("setup_scene(coll)")


def test_bounding_box_includes_the_atoms(monkeypatch):
    cfg = StyleConfig(atom_radius_scale=1.0)
    ns = _run_script(
        monkeypatch, bc.generate_script_from_mol(_two_atoms(), cfg))
    size = ns["bounding_box"]()[1]
    assert size == pytest.approx(2.0 + 2 * ns["ATOMS"][0]["radius"])


def test_camera_goes_back_for_a_square_or_tall_picture(monkeypatch):
    def distance(resolution):
        camera = _scene(monkeypatch, StyleConfig(), resolution=resolution)[2]
        return -camera.location.y

    wide = distance((1920, 1080))
    assert distance((1080, 1080)) == pytest.approx(wide)
    assert distance((4000, 1000)) == pytest.approx(wide * 4.0 * 9 / 16)


def test_fill_light_is_in_front_and_rim_light_behind(monkeypatch):
    lights = _scene(monkeypatch, StyleConfig())[1]
    key, fill, rim = (lights["BEP_" + n].location for n in ("Key", "Fill", "Rim"))
    assert key.y < 0 and fill.y < 0 < rim.y     # the camera looks along +Y
    assert key.x * fill.x < 0 and fill.z < key.z


def test_automatic_lights_are_as_bright_on_a_larger_molecule(monkeypatch):
    def irradiance(half):
        mol = FakeMol(symbols=["C", "C"], bonds=[],
                      coords=[(-half, 0.0, 0.0), (half, 0.0, 0.0)])
        key = _scene(monkeypatch, StyleConfig(), mol)[1]["BEP_Key"]
        return key.data.energy / key.location.length ** 2

    assert irradiance(30.0) == pytest.approx(irradiance(3.0))


def test_custom_sun_is_as_bright_as_an_area_light(monkeypatch):
    cfg = StyleConfig(use_custom_lights=True, custom_lights={
        "Sun": {"type": "SUN", "energy": 1000.0, "distance": 2.0},
        "Area": {"type": "AREA", "energy": 1000.0, "distance": 2.0}})
    lights = _scene(monkeypatch, cfg)[1]
    distance = lights["Area"].location.length
    assert lights["Area"].data.energy == 1000.0
    assert lights["Sun"].data.energy == pytest.approx(
        1000.0 / (math.pi * distance ** 2))


@pytest.mark.parametrize("layered", [False, True])
def test_turntable_curves_are_found_in_every_blender(monkeypatch, layered):
    ns = _run_script(
        monkeypatch, bc.generate_script_from_mol(_two_atoms(), StyleConfig()))
    curves = [object(), object()]
    action = types.SimpleNamespace(fcurves=curves)
    if layered:
        bag = types.SimpleNamespace(fcurves=curves)
        strip = types.SimpleNamespace(channelbags=[bag])
        action = types.SimpleNamespace(
            layers=[types.SimpleNamespace(strips=[strip])])
    assert ns["action_fcurves"](action) == curves


def test_turntable_reads_the_pivot_after_an_update():
    script = bc.generate_script_from_mol(
        _two_atoms(), StyleConfig(turntable_frames=24))
    turn = script[script.index("def setup_turntable"):]
    assert turn.index("view_layer.update()") < turn.index("matrix_world")


def test_labels_number_the_atoms_of_the_molecule():
    script = bc.generate_script_from_mol(
        make_benzene_like(), StyleConfig(label_mode="index"), [2, 3])
    assert "'index': 2," in script and "'index': 3," in script
    assert 'str(rec["index"])' in script


def test_ring_takes_colors_of_its_own_atoms_in_a_selection():
    cfg = StyleConfig(ring_style="panel", ring_color_mode="match_atoms",
                      atom_color_overrides={"0": "#FF0000"})
    atoms = [("C", (float(i), 0.0, 0.0)) for i in range(3)]
    record = bc._ring_records(atoms, [(0, 1, 2)], cfg, atom_keys=[5, 6, 7])[0]
    assert record["color"] == pytest.approx(
        bc.resolve_atom_color(cfg, "C"), abs=1e-3)


def test_curve_bond_lies_along_its_own_axis(monkeypatch):
    ns = _run_script(monkeypatch, bc.generate_script_from_mol(
        _two_atoms(), StyleConfig(bond_style="curve")))
    bpy = ns["bpy"]
    points = MagicMock()
    ends = [types.SimpleNamespace(co=None) for _i in range(2)]
    points.__getitem__.side_effect = ends.__getitem__
    spline = bpy.data.curves.new.return_value.splines.new.return_value
    spline.points = points
    ns["Vector"].to_track_quat = lambda self, *axes: (tuple(self), axes)
    obj = bpy.data.objects.new.return_value
    ns["create_bond_segment"](
        MagicMock(), "Bond", Vector((1.0, 0.0, 0.0)), Vector((1.0, 4.0, 0.0)),
        0.1, (0.5, 0.5, 0.5))
    assert [p.co[:3] for p in ends] == [(0.0, 0.0, -2.0), (0.0, 0.0, 2.0)]
    assert tuple(obj.location) == (1.0, 2.0, 0.0)
    assert obj.rotation_quaternion[1] == ("Z", "Y")


def test_metaballs_share_one_name_so_that_they_merge(monkeypatch):
    ns = _run_script(monkeypatch, bc.generate_script_from_mol(
        _two_atoms(), StyleConfig(atom_shape="metaball")))
    names = [ns["create_atom"](MagicMock(), i, rec).name
             for i, rec in enumerate(ns["ATOMS"])]
    assert names == ["Atoms", "Atoms"]


def test_materials_of_an_earlier_run_are_not_reused(monkeypatch):
    ns = _run_script(
        monkeypatch, bc.generate_script_from_mol(_two_atoms(), StyleConfig()))
    old = ns["bpy"].data.materials.new("Mat_plastic_C")
    made = ns["make_material"]("Mat_plastic_C", (1.0, 0.0, 0.0))
    assert made is not old
    assert ns["make_material"]("Mat_plastic_C", (1.0, 0.0, 0.0)) is made


def test_gradient_bond_glows_in_its_own_colors():
    script = bc.generate_script_from_mol(_two_atoms(), StyleConfig(
        material_preset="neon", bond_color_mode="gradient"))
    body = script[script.index("def make_gradient_material"):]
    body = body[:body.index("\ndef ")]
    assert 'inputs.get("Emission Color")' in body
    assert '["Emission Strength"], emission' in body
