"""Tests for the Blender-free glTF / USD mesh export."""

import json
import struct

import pytest

from conftest import make_benzene_like, make_ethanol_like

from blender_export_pro import mesh_export as me
from blender_export_pro.style_config import StyleConfig


def _parse_glb(blob):
    magic, version, total = struct.unpack("<4sII", blob[:12])
    assert magic == b"glTF"
    assert version == 2
    assert total == len(blob)
    jlen, jtag = struct.unpack("<I4s", blob[12:20])
    assert jtag == b"JSON"
    gltf = json.loads(blob[20:20 + jlen])
    off = 20 + jlen
    _blen, btag = struct.unpack("<I4s", blob[off:off + 8])
    assert btag == b"BIN\x00"
    return gltf


def test_unit_primitives_wound_counter_clockwise_outward():
    """glTF culls clockwise faces: inward winding makes surfaces look
    transparent (you see the far inside wall). Every triangle's facet
    normal must point away from the primitive's axis/center."""
    def facet_normal(p0, p1, p2):
        u = tuple(p1[k] - p0[k] for k in range(3))
        v = tuple(p2[k] - p0[k] for k in range(3))
        return me._cross(u, v)

    verts, _n, faces = me._unit_sphere()
    for t in range(0, len(faces), 3):
        p0, p1, p2 = (verts[faces[t + m]] for m in range(3))
        n = facet_normal(p0, p1, p2)
        c = tuple((p0[k] + p1[k] + p2[k]) / 3.0 for k in range(3))
        assert sum(n[k] * c[k] for k in range(3)) >= 0.0   # outward

    verts, _n, faces = me._unit_cylinder()
    for t in range(0, len(faces), 3):
        p0, p1, p2 = (verts[faces[t + m]] for m in range(3))
        n = facet_normal(p0, p1, p2)
        c = tuple((p0[k] + p1[k] + p2[k]) / 3.0 for k in range(3))
        assert n[0] * c[0] + n[1] * c[1] > 0.0             # radially outward


def test_glb_atom_jitter_makes_spheres_anisotropic():
    import random
    atoms = [("C", (0.0, 0.0, 0.0))]
    cfg = StyleConfig(atom_radius_mode="uniform", uniform_radius=1.0,
                      atom_jitter=0.8)
    (group, _rgba), = me.build_color_groups(atoms, [], cfg).values()

    # jitter draws three axis factors in order from the seeded rng
    rng = random.Random(42)
    expected = tuple(1.0 + rng.uniform(-0.8, 0.8) * 0.5 for _ in range(3))
    for axis in range(3):
        coords = [v[axis] for v in group.positions]
        half_extent = (max(coords) - min(coords)) / 2.0
        assert abs(half_extent - expected[axis]) < 1e-9

    # without jitter the sphere stays perfectly round
    cfg = StyleConfig(atom_radius_mode="uniform", uniform_radius=1.0)
    (group, _rgba), = me.build_color_groups(atoms, [], cfg).values()
    extents = {round(max(v[a] for v in group.positions)
                     - min(v[a] for v in group.positions), 9)
               for a in range(3)}
    assert extents == {2.0}


def test_usda_atom_jitter_adds_scale_op():
    atoms = [("C", (0.0, 0.0, 0.0))]
    usda = me.build_usda(atoms, [], StyleConfig(atom_jitter=0.5))
    assert "xformOp:scale" in usda
    assert '"xformOp:translate", "xformOp:scale"' in usda
    usda = me.build_usda(atoms, [], StyleConfig(atom_jitter=0.0))
    assert "xformOp:scale" not in usda


def test_glb_is_valid_and_has_geometry():
    atoms, bonds = me.extract_geometry(make_benzene_like())
    gltf = _parse_glb(me.build_glb(atoms, bonds, StyleConfig()))
    assert gltf["asset"]["version"] == "2.0"
    assert gltf["meshes"] and gltf["materials"] and gltf["accessors"]
    # every accessor count is positive
    assert all(a["count"] > 0 for a in gltf["accessors"])


def test_glb_chunks_are_4byte_aligned():
    atoms, bonds = me.extract_geometry(make_ethanol_like())
    blob = me.build_glb(atoms, bonds, StyleConfig())
    assert len(blob) % 4 == 0


def test_glb_merges_by_color():
    """Same-colored geometry shares a material (fewer materials than prims)."""
    atoms, bonds = me.extract_geometry(make_ethanol_like())  # C C O H, 3 bonds
    gltf = _parse_glb(me.build_glb(atoms, bonds, StyleConfig()))
    # 4 atoms + 3 bonds = 7 primitives; the two carbons share one material,
    # so the material count must be strictly fewer than the primitive count.
    assert len(gltf["materials"]) < len(atoms) + len(bonds)
    assert len(gltf["meshes"]) == len(gltf["materials"])


def test_glb_single_color_mode_one_material():
    atoms, bonds = me.extract_geometry(make_benzene_like())
    cfg = StyleConfig(color_mode="single", single_color="#808080",
                      bond_color_mode="single", bond_color="#808080")
    gltf = _parse_glb(me.build_glb(atoms, bonds, cfg))
    assert len(gltf["materials"]) == 1


def test_usda_structure():
    atoms, bonds = me.extract_geometry(make_benzene_like())
    usda = me.build_usda(atoms, bonds, StyleConfig())
    assert usda.startswith("#usda 1.0")
    assert usda.count("def Sphere") == 7        # 6 C + 1 Cl
    # 6 aromatic bonds drawn as double bonds, 1 single bond
    assert usda.count("def Cylinder") == 6 * 2 + 1
    assert "primvars:displayColor" in usda


def _benzene_with_rings(cfg):
    mol = make_benzene_like()
    atoms, bonds = me.extract_geometry(mol)
    rings = me.extract_rings(mol, None, cfg.ring_aromatic_only)
    ring_keys = [me.ring_key(r) for r in rings]
    return atoms, bonds, rings, ring_keys


def test_ring_plate_mesh_flat_and_thick():
    pts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    verts, normals, faces = me._ring_plate_mesh(pts, 0.0)
    assert len(verts) == len(normals) == 2 * 5   # centroid + corners, x2 faces
    assert len(faces) == 2 * 4 * 3               # two centroid fans of n tris
    verts, _normals, faces = me._ring_plate_mesh(pts, 0.2)
    assert len(faces) == (2 * 4 + 4 * 2) * 3     # fans + 2 tris per side quad
    zs = sorted({round(v[2], 6) for v in verts})
    assert zs == [-0.1, 0.1]                     # centered extrusion


def test_glb_ring_panel_is_transparent_material():
    cfg = StyleConfig(ring_style="panel", ring_color="#FF0000",
                      ring_opacity=0.5)
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg)
    gltf = _parse_glb(me.build_glb(atoms, bonds, cfg, rings=rings,
                                   ring_keys=ring_keys))
    blended = [m for m in gltf["materials"] if m.get("alphaMode") == "BLEND"]
    assert len(blended) == 1
    assert blended[0]["pbrMetallicRoughness"]["baseColorFactor"] == \
        [1.0, 0.0, 0.0, 0.5]
    assert blended[0]["doubleSided"] is True


def test_glb_ring_outline_adds_a_material():
    cfg_none = StyleConfig(ring_style="none")
    cfg_line = StyleConfig(ring_style="outline", ring_color="#00FF00")
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg_line)
    base = _parse_glb(me.build_glb(atoms, bonds, cfg_none))
    lined = _parse_glb(me.build_glb(atoms, bonds, cfg_line, rings=rings,
                                    ring_keys=ring_keys))
    assert len(lined["materials"]) == len(base["materials"]) + 1


def test_usda_ring_panel_and_outline():
    cfg = StyleConfig(ring_style="panel+outline", ring_opacity=0.4)
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg)
    usda = me.build_usda(atoms, bonds, cfg, rings=rings, ring_keys=ring_keys)
    assert 'def Mesh "RingPanel_000"' in usda
    assert "primvars:displayOpacity = [0.4]" in usda
    assert 'def Cylinder "RingLine_000_0"' in usda
    # a 6-ring outline is 6 segments
    assert usda.count("RingLine_000_") == 6


def test_glb_hidden_ring_adds_nothing():
    cfg_off = StyleConfig(ring_style="none")
    cfg_hidden = StyleConfig(
        ring_style="panel+outline",
        ring_overrides={"0-1-2-3-4-5": {"visible": False}})
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg_hidden)
    base = _parse_glb(me.build_glb(atoms, bonds, cfg_off))
    hidden = _parse_glb(me.build_glb(atoms, bonds, cfg_hidden, rings=rings,
                                     ring_keys=ring_keys))
    assert len(hidden["materials"]) == len(base["materials"])
    assert len(hidden["meshes"]) == len(base["meshes"])


def test_usda_hidden_ring_adds_nothing():
    cfg = StyleConfig(ring_style="panel+outline",
                      ring_overrides={"0-1-2-3-4-5": {"visible": False}})
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg)
    usda = me.build_usda(atoms, bonds, cfg, rings=rings, ring_keys=ring_keys)
    assert "RingPanel" not in usda
    assert "RingLine" not in usda


def test_glb_opaque_ring_plate_has_no_blend_mode():
    cfg = StyleConfig(ring_style="panel", ring_color="#FF0000",
                      ring_opacity=1.0)
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg)
    gltf = _parse_glb(me.build_glb(atoms, bonds, cfg, rings=rings,
                                   ring_keys=ring_keys))
    assert not any("alphaMode" in m for m in gltf["materials"])


def test_hide_all_bonds_in_glb_and_usda():
    atoms, bonds = me.extract_geometry(make_ethanol_like())
    cfg = StyleConfig(hide_all_bonds=True)
    usda = me.build_usda(atoms, bonds, cfg)
    assert "def Cylinder" not in usda
    assert usda.count("def Sphere") == len(atoms)
    gltf = _parse_glb(me.build_glb(atoms, bonds, cfg))
    assert gltf["meshes"]   # atoms still exported


def test_hidden_bonds_skipped_in_glb_and_usda():
    atoms, bonds = me.extract_geometry(make_ethanol_like())
    cfg = StyleConfig(bond_hidden={"1-2": True})
    usda = me.build_usda(atoms, bonds, cfg)
    assert usda.count("def Cylinder") == len(bonds) - 1

    base = _parse_glb(me.build_glb(atoms, bonds, StyleConfig()))
    trimmed = _parse_glb(me.build_glb(atoms, bonds, cfg))
    def total_indices(gltf):
        return sum(a["count"] for a in gltf["accessors"]
                   if a["type"] == "SCALAR")
    assert total_indices(trimmed) < total_indices(base)


def test_glb_split_bonds_use_both_atom_colors():
    """split mode: C-O bond halves join the C and O sphere color groups,
    so no blended bond material remains."""
    atoms, bonds = me.extract_geometry(make_ethanol_like())
    blended = _parse_glb(me.build_glb(atoms, bonds, StyleConfig()))
    split = _parse_glb(me.build_glb(
        atoms, bonds, StyleConfig(bond_color_mode="split")))
    # blend mode adds extra averaged bond colors; split reuses atom colors
    assert len(split["materials"]) < len(blended["materials"])


def test_usda_gradient_bonds_emit_slices():
    atoms, bonds = me.extract_geometry(make_ethanol_like())
    cfg = StyleConfig(bond_color_mode="gradient")
    usda = me.build_usda(atoms, bonds, cfg)
    from blender_export_pro.blender_codegen import GRADIENT_BOND_PIECES
    # C-C, C=O (two lines) and C-H
    assert usda.count("def Cylinder") == (1 + 2 + 1) * GRADIENT_BOND_PIECES


def test_noise_displacement_field():
    from blender_export_pro.blender_codegen import noise_displacement
    assert noise_displacement((1.0, 2.0, 3.0), 0.0, 1.5) == 0.0
    a = noise_displacement((1.0, 2.0, 3.0), 0.4, 1.5)
    b = noise_displacement((1.0, 2.0, 3.0), 0.4, 1.5)
    c = noise_displacement((3.0, 1.0, 2.0), 0.4, 1.5)
    assert a == b                     # deterministic
    assert abs(a) <= 0.4              # bounded by strength
    assert a != c                     # varies over space


def test_glb_noise_deforms_atoms_but_not_ring_plates():
    cfg_plain = StyleConfig(ring_style="panel", ring_color="#FF0000")
    cfg_noise = StyleConfig(ring_style="panel", ring_color="#FF0000",
                            deformation_noise=0.3)
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg_noise)

    def by_key(cfg):
        return {key: grp for key, (grp, _rgba) in me.build_color_groups(
            atoms, bonds, cfg, rings=rings, ring_keys=ring_keys).items()}

    plain, noisy = by_key(cfg_plain), by_key(cfg_noise)
    assert plain.keys() == noisy.keys()
    plate_key = "1.0000_0.0000_0.0000_0.5500"     # ring color at opacity
    for key in plain:
        if key == plate_key:
            assert plain[key].positions == noisy[key].positions
        else:
            assert plain[key].positions != noisy[key].positions


def test_deform_scope_atoms_vs_bonds_in_glb():
    """deform_atoms / deform_bonds gate the noise bake independently."""
    atoms = [("C", (0.0, 0.0, 0.0)), ("O", (2.0, 0.0, 0.0))]
    bonds = [(0, 1, 1, False)]

    def groups(cfg):
        return {k: g.positions for k, (g, _r) in
                me.build_color_groups(atoms, bonds, cfg).items()}

    plain = groups(StyleConfig())
    bonds_only = groups(StyleConfig(deformation_noise=0.3,
                                    deform_atoms=False, deform_bonds=True))
    atoms_only = groups(StyleConfig(deformation_noise=0.3,
                                    deform_atoms=True, deform_bonds=False))

    # C and O sphere groups are pure atoms; the averaged bond color group
    # is pure bond geometry.
    from blender_export_pro.blender_codegen import (
        resolve_atom_color, resolve_bond_color)
    cfg = StyleConfig()
    c_rgb = resolve_atom_color(cfg, "C")
    o_rgb = resolve_atom_color(cfg, "O")
    bond_key_ = "%.4f_%.4f_%.4f_%.4f" % (
        *resolve_bond_color(cfg, c_rgb, o_rgb), 1.0)
    atom_keys = [k for k in plain if k != bond_key_]

    assert plain[bond_key_] != bonds_only[bond_key_]
    assert all(plain[k] == bonds_only[k] for k in atom_keys)
    assert plain[bond_key_] == atoms_only[bond_key_]
    assert all(plain[k] != atoms_only[k] for k in atom_keys)


def test_curve_bonds_get_bend_twist_modifiers():
    from blender_export_pro import blender_codegen as bc
    atoms, bonds = me.extract_geometry(make_ethanol_like())
    script = bc.generate_script(
        atoms, bonds,
        StyleConfig(bond_style="curve", deformation_twist=45.0))
    assert '("MESH", "CURVE")' in script
    compile(script, "<generated>", "exec")


def test_usda_cylinder_degenerate_segment_is_empty():
    assert me._usda_cylinder("X", (0, 0, 0), (0, 0, 0), 0.1,
                             (1.0, 0.0, 0.0)) == []


def test_export_mesh_file_with_ring_style(tmp_path):
    cfg = StyleConfig(ring_style="panel+outline")
    for name in ("mol.glb", "mol.usda"):
        path = tmp_path / name
        me.export_mesh_file(make_benzene_like(), cfg, str(path))
        assert path.stat().st_size > 0


def test_export_mesh_file_glb(tmp_path):
    path = tmp_path / "mol.glb"
    me.export_mesh_file(make_benzene_like(), StyleConfig(), str(path))
    data = path.read_bytes()
    assert data[:4] == b"glTF"


def test_export_mesh_file_usda(tmp_path):
    path = tmp_path / "mol.usda"
    me.export_mesh_file(make_benzene_like(), StyleConfig(), str(path))
    assert path.read_text(encoding="utf-8").startswith("#usda 1.0")


def test_export_mesh_file_empty_raises(tmp_path):
    from conftest import FakeMol
    import pytest

    with pytest.raises(ValueError):
        me.export_mesh_file(FakeMol([], [], []), StyleConfig(),
                            str(tmp_path / "x.glb"))


def test_euler_identity_and_90deg():
    assert me._axis_angle_to_euler_xyz((1, 0, 0), 0) == (0, 0, 0)
    rx, ry, rz = me._axis_angle_to_euler_xyz((1, 0, 0), 90)
    assert abs(rx - 90) < 1e-6 and abs(ry) < 1e-6 and abs(rz) < 1e-6


# ----------------------------------------------- colors and material presets


def _carbon_material(**options):
    cfg = StyleConfig(color_mode="single", single_color="#808080", **options)
    gltf = _parse_glb(me.build_glb([("C", (0.0, 0.0, 0.0))], [], cfg))
    return gltf["materials"][0], gltf


def test_glb_colors_are_linear():
    material, _gltf = _carbon_material()
    color = material["pbrMetallicRoughness"]["baseColorFactor"]
    assert color == pytest.approx([0.21586, 0.21586, 0.21586, 1.0], abs=1e-4)


def test_usda_colors_are_linear():
    cfg = StyleConfig(color_mode="single", single_color="#808080")
    usda = me.build_usda([("C", (0.0, 0.0, 0.0))], [], cfg)
    assert "displayColor = [(0.215861, 0.215861, 0.215861)]" in usda


def test_glb_metal_has_metallic_roughness_and_tint():
    material, gltf = _carbon_material(material_preset="gold")
    pbr = material["pbrMetallicRoughness"]
    assert pbr["metallicFactor"] == 1.0
    assert pbr["roughnessFactor"] == pytest.approx(
        me.material_params(StyleConfig(material_preset="gold"))["roughness"])
    red, _green, blue, _alpha = pbr["baseColorFactor"]
    assert blue == pytest.approx(red * 0.34)
    assert "extensionsUsed" not in gltf


def test_glb_roughness_override():
    material, _gltf = _carbon_material(roughness_override=0.9)
    assert material["pbrMetallicRoughness"]["roughnessFactor"] == 0.9


def test_glass_is_see_through_in_glb_and_usda():
    material, _gltf = _carbon_material(material_preset="glass")
    assert material["alphaMode"] == "BLEND"
    assert material["pbrMetallicRoughness"]["baseColorFactor"][3] == 0.35
    usda = me.build_usda([("C", (0.0, 0.0, 0.0))], [],
                         StyleConfig(material_preset="glass"))
    assert "displayOpacity = [0.35]" in usda


def test_glb_neon_glows():
    material, gltf = _carbon_material(material_preset="neon")
    assert material["emissiveFactor"] == pytest.approx([0.21586] * 3, abs=1e-4)
    strength = material["extensions"]["KHR_materials_emissive_strength"]
    assert strength["emissiveStrength"] > 1.0
    assert gltf["extensionsUsed"] == ["KHR_materials_emissive_strength"]


def test_ring_plate_keeps_its_plain_material():
    cfg = StyleConfig(ring_style="panel", ring_opacity=1.0,
                      material_preset="gold", color_mode="single",
                      single_color="#FF0000", ring_color="#FF0000",
                      bond_color_mode="split")
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg)
    gltf = _parse_glb(me.build_glb(atoms, bonds, cfg, rings=rings,
                                   ring_keys=ring_keys))
    metallic = sorted(m["pbrMetallicRoughness"]["metallicFactor"]
                      for m in gltf["materials"])
    assert metallic == [0.0, 1.0]


@pytest.mark.parametrize("pts", [
    [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
    [(0, 1, 0), (1, 1, 0), (1, 0, 0), (0, 0, 0)],
])
def test_ring_plate_triangles_face_the_way_of_their_normals(pts):
    verts, normals, faces = me._ring_plate_mesh(pts, 0.2)
    for t in range(0, len(faces), 3):
        a, b, c = (verts[i] for i in faces[t:t + 3])
        facet = me._cross([b[k] - a[k] for k in range(3)],
                          [c[k] - a[k] for k in range(3)])
        assert sum(facet[k] * normals[faces[t]][k] for k in range(3)) > 0.0


def test_usda_ring_plate_is_not_subdivided():
    cfg = StyleConfig(ring_style="panel")
    atoms, bonds, rings, ring_keys = _benzene_with_rings(cfg)
    usda = me.build_usda(atoms, bonds, cfg, rings=rings, ring_keys=ring_keys)
    assert 'uniform token subdivisionScheme = "none"' in usda


# -------------------------------------------------------- the file it writes


@pytest.mark.parametrize("name", ["mol.glb", "mol.usda"])
def test_failed_export_keeps_the_old_file(tmp_path, monkeypatch, name):
    path = tmp_path / name
    path.write_text("old", encoding="utf-8")

    def fail(*_args, **_kwargs):
        raise RuntimeError("x")

    monkeypatch.setattr(me, "build_glb", fail)
    monkeypatch.setattr(me, "build_usda", fail)
    with pytest.raises(RuntimeError):
        me.export_mesh_file(make_benzene_like(), StyleConfig(), str(path))
    assert path.read_text(encoding="utf-8") == "old"


@pytest.mark.parametrize("chosen, selected_filter, path", [
    ("d/molecule.glb", "USD ASCII (*.usda)", "d/molecule.usda"),
    ("d/molecule.glb", "glTF binary (*.glb)", "d/molecule.glb"),
    ("d/mol", "USD ASCII (*.usda)", "d/mol.usda"),
    ("d/mol", "", "d/mol.glb"),
    ("d/mol.usda", "glTF binary (*.glb)", "d/mol.usda"),
    ("d/mol.USD", "glTF binary (*.glb)", "d/mol.USD"),
])
def test_mesh_output_path(chosen, selected_filter, path):
    assert me.mesh_output_path(chosen, selected_filter) == path


def test_export_message_names_what_is_missing():
    assert me.export_message(StyleConfig(), "d/m.glb") == \
        "3D model exported: m.glb"
    cfg = StyleConfig(label_mode="index", deformation_twist=10.0,
                      material_preset="gold", deformation_noise=0.1,
                      shade_smooth=False)
    assert me.parts_left_out(cfg, "m.glb") == ["labels", "bend/twist", "facets"]
    assert me.parts_left_out(cfg, "m.usda") == [
        "labels", "bend/twist", "noise", "facets", "metal/roughness"]
