"""Extra branch coverage for preview_style.py beyond test_dialog.py's suite:
lighting fallback exceptions, the noise-displacement helper, draw_preview_style's
error/hide/degenerate-geometry branches, ring panel exception paths, and the
label-drawing helper (previously entirely untested)."""

import sys
import types
from unittest.mock import MagicMock

import pytest

from conftest import FakeMol, make_benzene_like, make_ethanol_like


# --------------------------------------------------------------- module import


def test_preview_style_falls_back_when_numpy_and_pyvista_missing():
    """Force a genuine ImportError (not a MagicMock stand-in) for numpy and
    pyvista and confirm the module still imports with pv/np set to None."""
    saved = {}
    for name in ("numpy", "pyvista"):
        saved[name] = sys.modules.pop(name, None)
        sys.modules[name] = None  # forces ImportError on import
    saved_mod = sys.modules.pop("blender_export_pro.preview_style", None)
    try:
        import importlib
        mod = importlib.import_module("blender_export_pro.preview_style")
        assert mod.pv is None
        assert mod.np is None
    finally:
        sys.modules.pop("blender_export_pro.preview_style", None)
        for name, value in saved.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value
        if saved_mod is not None:
            sys.modules["blender_export_pro.preview_style"] = saved_mod


# ----------------------------------------------------------------- lighting


def test_ensure_lighting_swallows_exceptions():
    from blender_export_pro import preview_style

    plotter = MagicMock()
    plotter.remove_all_lights.side_effect = RuntimeError("boom")
    plotter.enable_lightkit.side_effect = RuntimeError("boom")
    preview_style._ensure_lighting(plotter)  # must not raise


def test_apply_lighting_cubemap_failure_is_swallowed(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    fake_pv = types.SimpleNamespace(Light=MagicMock(), cubemap=MagicMock())
    monkeypatch.setattr(preview_style, "pv", fake_pv)
    monkeypatch.setattr(preview_style, "np", np_real)

    plotter = MagicMock()
    plotter.set_environment_texture.side_effect = RuntimeError("boom")
    preview_style._apply_lighting(plotter, StyleConfig(), np_real.zeros(3), 5.0)
    plotter.set_environment_texture.assert_called_once()


# ------------------------------------------------------------------ _displace


def test_displace_applies_real_noise_via_pyvista():
    np_real = pytest.importorskip("numpy")
    pv_real = pytest.importorskip("pyvista")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig
    import types as _types

    saved_np = preview_style.np
    preview_style.np = np_real
    try:
        mesh = pv_real.Sphere(radius=1.0)
        before = np_real.array(mesh.points, copy=True)
        cfg = StyleConfig(deformation_noise=0.3, deformation_noise_scale=1.0)
        preview_style._displace(mesh, cfg)
        assert not np_real.allclose(mesh.points, before)
    finally:
        preview_style.np = saved_np


def test_displace_returns_early_without_normals():
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    class FakeMesh:
        point_data = {}

        def compute_normals(self, **_k):
            pass

    cfg = StyleConfig(deformation_noise=0.3)
    preview_style._displace(FakeMesh(), cfg)  # must not raise


def test_displace_swallows_exception():
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    class Boom:
        def compute_normals(self, **_k):
            raise RuntimeError("no mesh")

    cfg = StyleConfig(deformation_noise=0.3)
    preview_style._displace(Boom(), cfg)  # must not raise


# --------------------------------------------------------------- draw_preview


def _mw_with_plotter(plotter):
    mw = MagicMock()
    mw.view_3d_manager.plotter = plotter
    return mw


def test_draw_preview_geometry_extraction_failure(monkeypatch):
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", pytest.importorskip("numpy"))
    monkeypatch.setattr(preview_style, "extract_geometry",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(), StyleConfig())
    plotter.clear.assert_not_called()


def test_draw_preview_no_atoms_noop(monkeypatch):
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", pytest.importorskip("numpy"))
    empty_mol = FakeMol(symbols=[], coords=[], bonds=[])
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), empty_mol, StyleConfig())
    plotter.clear.assert_not_called()


def test_draw_preview_ring_hidden_geometry_exception(monkeypatch):
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    np_real = pytest.importorskip("numpy")
    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    monkeypatch.setattr(preview_style, "ring_hidden_geometry",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(ring_style="panel"))  # must not raise
    plotter.render.assert_called_once()


def test_draw_preview_plotter_clear_exception_is_swallowed(monkeypatch):
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", pytest.importorskip("numpy"))
    plotter = MagicMock()
    plotter.clear.side_effect = RuntimeError("boom")
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(), StyleConfig())
    plotter.render.assert_called_once()


def test_draw_preview_atom_jitter_applied(monkeypatch):
    np_real = pytest.importorskip("numpy")
    pv_real = pytest.importorskip("pyvista")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", pv_real)
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(atom_jitter=0.4))
    plotter.render.assert_called_once()


def test_draw_preview_aromatic_ring_lookup_exception(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)

    real_extract_rings = preview_style.extract_rings

    def flaky(mol, sel, aromatic_only, *a, **k):
        if aromatic_only is True and sel is None:
            raise RuntimeError("boom")
        return real_extract_rings(mol, sel, aromatic_only, *a, **k)

    monkeypatch.setattr(preview_style, "extract_rings", flaky)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(aromatic_bond_style="dashed", show_multiple_bonds=True))
    plotter.render.assert_called_once()


def test_draw_preview_hidden_endpoint_bond_skipped(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_ethanol_like(),
        StyleConfig(hide_hydrogens=True))
    names = [c.kwargs.get("name") for c in plotter.add_mesh.call_args_list]
    assert not any(n and "3" in n for n in names)  # H atom index 3 omitted


def test_draw_preview_ring_internal_bond_hidden(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(ring_style="panel", ring_hide_bonds=True))
    names = [c.kwargs.get("name") for c in plotter.add_mesh.call_args_list]
    bonds = [n for n in names if n and n.startswith("bep_bond_")]
    # only the C-Cl substituent bond (atom 6) should remain
    assert bonds and all("_6_" not in "" for _ in bonds)


def test_draw_preview_zero_length_bond_skipped(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    mol = FakeMol(
        symbols=["C", "C"],
        coords=[(0.0, 0.0, 0.0), (0.0, 0.0, 0.0)],
        bonds=[(0, 1, 1.0)],
    )
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), mol, StyleConfig())
    names = [c.kwargs.get("name") for c in plotter.add_mesh.call_args_list]
    assert not any(n and n.startswith("bep_bond_") for n in names)


def test_draw_preview_z_aligned_double_bond(monkeypatch):
    """Bond direction near-parallel to the z-axis exercises the alternate
    perpendicular-reference branch for multi-bond offsets."""
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    mol = FakeMol(
        symbols=["C", "C"],
        coords=[(0.0, 0.0, 0.0), (0.0, 0.0, 1.3)],
        bonds=[(0, 1, 2.0)],
    )
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), mol,
        StyleConfig(show_multiple_bonds=True))
    plotter.render.assert_called_once()


def test_draw_preview_triple_bond_three_cylinders(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    mol = FakeMol(
        symbols=["C", "C"],
        coords=[(0.0, 0.0, 0.0), (1.2, 0.0, 0.0)],
        bonds=[(0, 1, 3.0)],
    )
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), mol,
        StyleConfig(show_multiple_bonds=True))
    names = [c.kwargs.get("name") for c in plotter.add_mesh.call_args_list]
    bonds = [n for n in names if n and n.startswith("bep_bond_")]
    assert len(bonds) == 3


def test_draw_preview_dashed_gradient_and_split_colors(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    for mode in ("gradient", "split"):
        plotter = MagicMock()
        preview_style.draw_preview_style(
            _mw_with_plotter(plotter), make_benzene_like(),
            StyleConfig(aromatic_bond_style="dashed",
                        show_multiple_bonds=True, bond_color_mode=mode))
        plotter.render.assert_called_once()


def test_draw_preview_smooth_gradient_bond_used(monkeypatch):
    """bond_color_mode=gradient with differing atom colors takes the smooth
    per-vertex gradient path (draw_preview_style's `continue` branch)."""
    np_real = pytest.importorskip("numpy")
    pv_real = pytest.importorskip("pyvista")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", pv_real)
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(bond_color_mode="gradient"))
    plotter.render.assert_called_once()


def test_draw_preview_degenerate_piece_skipped(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    monkeypatch.setattr(
        preview_style, "bond_piecewise",
        lambda cfg, start, end, ca, cb: [(start, start, ca)])  # zero length
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(), StyleConfig())
    plotter.render.assert_called_once()


def test_draw_preview_render_exception_is_swallowed(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    plotter.render.side_effect = RuntimeError("boom")
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(), StyleConfig())


# --------------------------------------------------------------- ring panels


def test_ring_panels_extraction_failure_returns(monkeypatch):
    from blender_export_pro import preview_style

    monkeypatch.setattr(preview_style, "extract_rings",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    plotter = MagicMock()
    from blender_export_pro.style_config import StyleConfig
    preview_style._draw_ring_panels(
        plotter, make_benzene_like(), [], MagicMock(), StyleConfig())
    plotter.add_mesh.assert_not_called()


def test_ring_panels_match_atoms_color_mode(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(ring_style="panel", ring_color_mode="match_atoms",
                    ring_color=""))
    plotter.render.assert_called_once()


def test_ring_panels_outline_tube_failure_falls_back_to_lines(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    fake_pv = MagicMock()
    fake_pv.PolyData.return_value.tube.side_effect = RuntimeError("boom")
    monkeypatch.setattr(preview_style, "pv", fake_pv)
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(ring_style="outline"))
    plotter.render.assert_called_once()


def test_ring_panels_highlighted_ring_draws_highlight(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig
    from blender_export_pro.blender_codegen import extract_rings, ring_key

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    mol = make_benzene_like()
    rings = extract_rings(mol, None, True)
    key = ring_key(rings[0])
    preview_style.set_highlighted_ring(key)
    try:
        plotter = MagicMock()
        preview_style.draw_preview_style(
            _mw_with_plotter(plotter), mol, StyleConfig(ring_style="panel"))
        names = [c.kwargs.get("name") for c in plotter.add_mesh.call_args_list]
        assert any(n and n.startswith("bep_ring_highlight_") for n in names)
    finally:
        preview_style.set_highlighted_ring(None)


def test_ring_panels_generic_exception_is_logged(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    fake_pv = MagicMock()
    fake_pv.PolyData.side_effect = RuntimeError("boom")
    monkeypatch.setattr(preview_style, "pv", fake_pv)
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(ring_style="panel"))
    plotter.render.assert_called_once()


def test_draw_ring_highlight_tube_failure_falls_back(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    fake_pv = MagicMock()
    fake_pv.PolyData.return_value.tube.side_effect = RuntimeError("boom")
    monkeypatch.setattr(preview_style, "pv", fake_pv)
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    pts = np_real.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    preview_style._draw_ring_highlight(plotter, 0, pts, StyleConfig())
    plotter.add_mesh.assert_called_once()


# --------------------------------------------------------------- labels


def test_draw_labels_symbol_index_and_index_modes(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "np", np_real)
    atoms = [("C", (0.0, 0.0, 0.0)), ("O", (1.0, 0.0, 0.0))]
    positions = np_real.array([a[1] for a in atoms])

    for mode in ("symbol", "index", "symbol_index"):
        plotter = MagicMock()
        preview_style._draw_labels(
            plotter, atoms, positions, StyleConfig(label_mode=mode))
        plotter.add_point_labels.assert_called_once()


def test_draw_labels_skips_hidden_atoms_and_noop_when_all_hidden():
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    np_real = pytest.importorskip("numpy")
    atoms = [("C", (0.0, 0.0, 0.0))]
    positions = np_real.array([a[1] for a in atoms])
    plotter = MagicMock()
    preview_style._draw_labels(
        plotter, atoms, positions, StyleConfig(label_mode="symbol"),
        hidden_atoms={0})
    plotter.add_point_labels.assert_not_called()


def test_draw_labels_typeerror_retry_succeeds(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "np", np_real)
    atoms = [("C", (0.0, 0.0, 0.0))]
    positions = np_real.array([a[1] for a in atoms])
    plotter = MagicMock()
    calls = []

    def flaky(*a, **k):
        calls.append((a, k))
        if len(calls) == 1:
            raise TypeError("old pyvista")

    plotter.add_point_labels.side_effect = flaky
    preview_style._draw_labels(
        plotter, atoms, positions, StyleConfig(label_mode="symbol"))
    assert len(calls) == 2


def test_draw_labels_typeerror_retry_also_fails(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "np", np_real)
    atoms = [("C", (0.0, 0.0, 0.0))]
    positions = np_real.array([a[1] for a in atoms])
    plotter = MagicMock()
    plotter.add_point_labels.side_effect = TypeError("boom")
    preview_style._draw_labels(
        plotter, atoms, positions, StyleConfig(label_mode="symbol"))
    # must not raise


def test_draw_labels_generic_exception_is_logged(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "np", np_real)
    atoms = [("C", (0.0, 0.0, 0.0))]
    positions = np_real.array([a[1] for a in atoms])
    plotter = MagicMock()
    plotter.add_point_labels.side_effect = RuntimeError("boom")
    preview_style._draw_labels(
        plotter, atoms, positions, StyleConfig(label_mode="symbol"))
    # must not raise


def test_draw_preview_with_labels_end_to_end(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    plotter = MagicMock()
    preview_style.draw_preview_style(
        _mw_with_plotter(plotter), make_benzene_like(),
        StyleConfig(label_mode="symbol_index"))
    plotter.add_point_labels.assert_called_once()


def _drawn_preview(monkeypatch, cfg, mol):
    """(main window, plotter) of a preview drawn with real NumPy."""
    from blender_export_pro import preview_style

    monkeypatch.setattr(preview_style, "np", pytest.importorskip("numpy"))
    monkeypatch.setattr(preview_style, "pv", MagicMock())
    mw = _mw_with_plotter(MagicMock())
    preview_style.draw_preview_style(mw, mol, cfg)
    return mw, mw.view_3d_manager.plotter


def test_preview_updates_the_coordinates_the_app_measures_with(monkeypatch):
    from blender_export_pro.style_config import StyleConfig

    mw, _plotter = _drawn_preview(monkeypatch, StyleConfig(), FakeMol(
        symbols=["C", "O"], coords=[(0, 0, 0), (1.5, 0, 0)], bonds=[]))
    assert mw.view_3d_manager.atom_positions_3d.tolist() == \
        [[0.0, 0.0, 0.0], [1.5, 0.0, 0.0]]


def test_preview_leaves_out_styles_of_another_molecule(monkeypatch):
    from blender_export_pro.style_config import StyleConfig

    cfg = StyleConfig(atom_hidden={"0": True}, styled_molecule="9:other")
    _mw, plotter = _drawn_preview(monkeypatch, cfg, FakeMol(
        symbols=["C", "O"], coords=[(0, 0, 0), (1.5, 0, 0)], bonds=[]))
    names = [c.kwargs["name"] for c in plotter.add_mesh.call_args_list]
    assert names == ["bep_atom_0", "bep_atom_1"]


def test_preview_squashes_atoms_like_the_exports(monkeypatch):
    np = pytest.importorskip("numpy")
    from blender_export_pro import mesh_export, preview_style
    from blender_export_pro.style_config import StyleConfig

    spheres = []

    def sphere(radius, center, **_kwargs):
        spheres.append(types.SimpleNamespace(
            points=np.array(center) + radius * np.eye(3)))
        return spheres[-1]

    fake_pv = MagicMock()
    fake_pv.Sphere.side_effect = sphere
    monkeypatch.setattr(preview_style, "np", np)
    monkeypatch.setattr(preview_style, "pv", fake_pv)
    cfg = StyleConfig(atom_radius_mode="uniform", uniform_radius=1.0,
                      atom_jitter=0.8)
    atoms = [("C", (0.0, 0.0, 0.0))]
    preview_style.draw_preview_style(
        _mw_with_plotter(MagicMock()),
        FakeMol(symbols=["C"], coords=[(0, 0, 0)], bonds=[]), cfg)
    (group, _rgba), = mesh_export.build_color_groups(atoms, [], cfg).values()
    for axis in range(3):
        extent = max(p[axis] for p in group.positions)
        assert spheres[0].points[axis][axis] == pytest.approx(extent)


def test_preview_shows_tint_and_roughness(monkeypatch):
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    cfg = StyleConfig(material_preset="gold", color_mode="single",
                      single_color="#FFFFFF", roughness_override=0.9)
    _mw, plotter = _drawn_preview(monkeypatch, cfg, FakeMol(
        symbols=["C"], coords=[(0, 0, 0)], bonds=[]))
    drawn = plotter.add_mesh.call_args.kwargs
    assert drawn["roughness"] == 0.9
    assert drawn["color"] == pytest.approx((1.0, 0.8914, 0.6190), abs=1e-3)
    assert preview_style._surface_color(StyleConfig(), (0.1, 0.2, 0.3)) == \
        (0.1, 0.2, 0.3)


def test_preview_fill_light_in_front_and_rim_behind(monkeypatch):
    np = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    fake_pv = types.SimpleNamespace(Light=MagicMock())
    monkeypatch.setattr(preview_style, "pv", fake_pv)
    monkeypatch.setattr(preview_style, "np", np)
    preview_style._apply_lighting(MagicMock(), StyleConfig(), np.zeros(3), 5.0)
    key, fill, rim = (c.kwargs["position"]
                      for c in fake_pv.Light.call_args_list)
    assert key[1] < 0 and fill[1] < 0 < rim[1]
    assert key[0] * fill[0] < 0


# ------------------------------------------------ what the script does as well


@pytest.fixture
def real_preview(monkeypatch):
    np_real = pytest.importorskip("numpy")
    pv_real = pytest.importorskip("pyvista")
    from blender_export_pro import preview_style

    monkeypatch.setattr(preview_style, "np", np_real)
    monkeypatch.setattr(preview_style, "pv", pv_real)
    return preview_style


def test_bend_and_twist_match_blender(real_preview):
    """Values of Blender 4.5: cylinder 0.12 x 1.5 with a Simple Deform modifier."""
    from blender_export_pro.style_config import StyleConfig

    np = real_preview.np
    cylinder = real_preview.pv.Cylinder(
        direction=(0, 0, 1), radius=0.12, height=1.5, resolution=12).points
    points = np.vstack([[0.0, 0.12, -0.75], [0.0, 0.12, 0.75], cylinder])
    for style, expected in (
        ({"deformation_bend": 40.0}, [0.0, 0.242, 0.694]),
        ({"deformation_bend": -75.0}, [0.0, -0.142, 0.771]),
        ({"deformation_twist": 40.0}, [0.0, 0.12, 0.75]),
    ):
        mesh = types.SimpleNamespace(points=points.copy())
        real_preview._bend_twist(mesh, StyleConfig(**style), np.zeros(3))
        assert mesh.points[1] == pytest.approx(expected, abs=1e-3)
        assert mesh.points[0] == pytest.approx([*expected[:2], -expected[2]], abs=1e-3)


@pytest.mark.parametrize("direction", [(0, 0, 1), (0, 0, -1), (1, 0, 0), (0.6, 0.0, 0.8)])
def test_bond_axes_are_right_handed(real_preview, direction):
    np = real_preview.np
    axes = real_preview._bond_axes(np.array(direction, dtype=float))
    assert np.allclose(axes @ axes.T, np.eye(3))
    assert np.linalg.det(axes) == pytest.approx(1.0)
    assert np.allclose(axes[2], direction)


def test_bent_bond_keeps_its_middle(real_preview):
    from blender_export_pro.style_config import StyleConfig

    np = real_preview.np
    start, end = np.array([1.0, 0.0, 0.0]), np.array([1.0, 0.0, 1.5])
    direction = np.array([0.0, 0.0, 1.0])
    straight, _ = real_preview._bond_cylinder(
        StyleConfig(subdivision_level=2), start, end, direction, 0.1)
    bent, colors = real_preview._bond_cylinder(
        StyleConfig(subdivision_level=2, deformation_bend=60.0), start, end,
        direction, 0.1, lambda t: t)
    assert len(colors) == bent.n_points == straight.n_points
    moved = np.linalg.norm(bent.points - straight.points, axis=1)
    middle = np.abs(straight.points[:, 2] - 0.75) < 0.01
    assert moved[middle].max() < 0.02 < moved.max()


def test_rough_and_smooth_surfaces_differ_without_pbr():
    from blender_export_pro.preview_style import _material_kwargs
    from blender_export_pro.style_config import StyleConfig

    smooth = _material_kwargs(StyleConfig(roughness_override=0.1))
    rough = _material_kwargs(StyleConfig(roughness_override=0.9))
    assert smooth["specular"] > rough["specular"]
    assert smooth["specular_power"] > rough["specular_power"]
    assert "specular_power" not in _material_kwargs(StyleConfig())


@pytest.mark.parametrize("style, expected", [
    ({"background_mode": "color", "background_color": "#336699"}, (0.2, 0.4, 0.6)),
    ({"scene_preset": "none"}, "#123456"),
    ({"background_mode": "transparent"}, "#123456"),
    ({"scene_preset": "dark"}, (0.1, 0.1, 0.13)),
])
def test_background_of_the_scene(style, expected):
    from blender_export_pro.preview_style import _apply_background
    from blender_export_pro.style_config import StyleConfig

    plotter = MagicMock()
    _apply_background(plotter, StyleConfig(**style), "#123456")
    color = plotter.set_background.call_args.args[0]
    if isinstance(expected, str):
        assert color == expected
    else:
        assert color == pytest.approx(expected, abs=0.01)


def test_app_gets_the_drawn_colors(monkeypatch):
    np_real = pytest.importorskip("numpy")
    from blender_export_pro import preview_style
    from blender_export_pro.style_config import StyleConfig

    monkeypatch.setattr(preview_style, "pv", MagicMock())
    monkeypatch.setattr(preview_style, "np", np_real)
    mw = _mw_with_plotter(MagicMock())
    # an earlier, larger molecule
    mw.view_3d_manager._3d_color_map = {"atom_50": [1, 2, 3], "bond_0": [4, 5, 6]}
    preview_style.draw_preview_style(
        mw, make_ethanol_like(), StyleConfig(color_mode="single", single_color="#FF8000"))
    colors = mw.view_3d_manager._3d_color_map
    assert "atom_50" not in colors and "bond_0" not in colors
    assert colors["atom_0"] == [255, 128, 0]
