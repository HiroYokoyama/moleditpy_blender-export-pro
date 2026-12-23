"""Tests for StyleConfig serialization, coercion, presets and settings I/O."""

import json

from conftest import FakeMol, make_benzene_like, make_ethanol_like

from blender_export_pro import style_config as sc
from blender_export_pro.style_config import StyleConfig


def test_round_trip():
    cfg = StyleConfig(atom_shape="ico_sphere", bond_radius=0.2, turntable_frames=90)
    data = cfg.to_dict()
    restored = StyleConfig()
    restored.update_from_dict(data)
    assert restored == cfg


def test_touched_flag_defaults_false_and_is_not_serialized():
    cfg = StyleConfig()
    assert cfg.is_touched() is False
    assert "_touched" not in cfg.to_dict()

    cfg.mark_touched()
    assert cfg.is_touched() is True
    assert "_touched" not in cfg.to_dict()  # still a private, non-field flag


def test_reset_defaults_clears_touched():
    cfg = StyleConfig()
    cfg.mark_touched()
    cfg.reset_defaults()
    assert cfg.is_touched() is False


def test_update_ignores_unknown_keys():
    cfg = StyleConfig()
    cfg.update_from_dict({"no_such_field": 1, "atom_jitter": 0.4})
    assert cfg.atom_jitter == 0.4
    assert not hasattr(cfg, "no_such_field")


def test_update_coerces_types():
    cfg = StyleConfig()
    cfg.update_from_dict(
        {"atom_subdivisions": "5", "bond_radius": "0.3", "shade_smooth": 0}
    )
    assert cfg.atom_subdivisions == 5
    assert cfg.bond_radius == 0.3
    assert cfg.shade_smooth is False


def test_update_ignores_bad_values():
    cfg = StyleConfig()
    cfg.update_from_dict({"bond_radius": "not-a-number"})
    assert cfg.bond_radius == StyleConfig().bond_radius


def test_update_non_dict_is_noop():
    cfg = StyleConfig()
    cfg.update_from_dict(None)
    cfg.update_from_dict("junk")
    assert cfg == StyleConfig()


def test_atom_overrides_round_trip():
    cfg = StyleConfig(hydrogen_scale=0.5,
                      atom_overrides={"4": {"scale": 2.0}})
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.hydrogen_scale == 0.5
    assert restored.atom_overrides == {"4": {"scale": 2.0}}


def test_new_feature_fields_round_trip():
    cfg = StyleConfig(
        bond_color_mode="single", bond_color="#123456",
        element_colors={"C": "#333333", "O": "#FF0000"},
        render_on_run=True, render_output_path="C:/out/x.png",
        image_format="JPEG")
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.bond_color_mode == "single"
    assert restored.bond_color == "#123456"
    assert restored.element_colors == {"C": "#333333", "O": "#FF0000"}
    assert restored.render_on_run is True
    assert restored.render_output_path == "C:/out/x.png"
    assert restored.image_format == "JPEG"


def test_label_and_color_override_round_trip():
    cfg = StyleConfig(label_mode="symbol_index", label_size=0.5,
                      atom_color_overrides={"1": "#123456"})
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.label_mode == "symbol_index"
    assert restored.label_size == 0.5
    assert restored.atom_color_overrides == {"1": "#123456"}


def test_visibility_and_light_fields_round_trip():
    cfg = StyleConfig(
        hide_hydrogens=True,
        atom_hidden={"3": True, "7": True},
        key_light_azimuth=30.0, key_light_elevation=60.0,
        key_light_strength=2.0, light_distance_scale=4.0,
        use_custom_lights=True,
        custom_lights={"Key": {"type": "SUN", "energy": 5.0,
                               "color": "#FFEECC"}})
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.hide_hydrogens is True
    assert restored.atom_hidden == {"3": True, "7": True}
    assert restored.key_light_azimuth == 30.0
    assert restored.use_custom_lights is True
    assert restored.custom_lights["Key"]["type"] == "SUN"


def test_bond_scale_and_scene_scale_fields_round_trip():
    cfg = StyleConfig(multi_bond_scale=1.0, fill_light_strength=0.6,
                      rim_light_strength=0.1, camera_distance_scale=4.5)
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.multi_bond_scale == 1.0
    assert restored.fill_light_strength == 0.6
    assert restored.rim_light_strength == 0.1
    assert restored.camera_distance_scale == 4.5
    # defaults preserve the historical hardcoded look
    default = StyleConfig()
    assert default.multi_bond_scale == 0.7
    assert default.fill_light_strength == 0.3
    assert default.rim_light_strength == 0.5
    assert default.camera_distance_scale == 3.2


def test_ring_style_options_and_new_ring_fields():
    assert sc.RING_STYLES == ("none", "panel", "outline", "panel+outline")
    default = StyleConfig()
    assert default.ring_bevel is True
    assert default.ring_outline_radius == 0.04

    cfg = StyleConfig(ring_style="panel+outline", ring_bevel=False,
                      ring_outline_radius=0.1)
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.ring_style == "panel+outline"
    assert restored.ring_bevel is False
    assert restored.ring_outline_radius == 0.1


def test_load_settings_bad_or_non_dict_json(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(sc, "settings_path", lambda: str(settings))

    settings.write_text("{ not json", encoding="utf-8")
    assert sc.load_settings() == {}

    settings.write_text('["a", "list"]', encoding="utf-8")
    assert sc.load_settings() == {}


def test_every_field_survives_project_save_load():
    """The .pmeprj handlers are to_dict -> JSON -> update_from_dict; every
    single StyleConfig field (current and future) must round-trip."""
    import json
    from dataclasses import fields

    src = StyleConfig()
    for f in fields(StyleConfig):
        cur = getattr(src, f.name)
        if isinstance(cur, bool):
            setattr(src, f.name, not cur)
        elif isinstance(cur, int):
            setattr(src, f.name, cur + 3)
        elif isinstance(cur, float):
            setattr(src, f.name, cur + 0.125)
        elif isinstance(cur, dict):
            setattr(src, f.name, {"9-9": True} if "hidden" in f.name
                    else {"key": {"visible": False}})
        else:
            setattr(src, f.name, (cur + "_x") if cur else "changed")

    restored = StyleConfig()
    restored.update_from_dict(json.loads(json.dumps(src.to_dict())))
    mismatched = [f.name for f in fields(StyleConfig)
                  if getattr(restored, f.name) != getattr(src, f.name)]
    assert not mismatched, mismatched


def test_bond_hidden_round_trip():
    cfg = StyleConfig(bond_hidden={"3-7": True, "0-1": True})
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.bond_hidden == {"3-7": True, "0-1": True}


def test_ring_hide_fields_round_trip():
    cfg = StyleConfig(ring_hide_atoms=True, ring_hide_bonds=True,
                      ring_overrides={"0-1-2": {"hide_atoms": True}})
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.ring_hide_atoms is True
    assert restored.ring_hide_bonds is True
    assert restored.ring_overrides == {"0-1-2": {"hide_atoms": True}}


def test_ring_overrides_round_trip():
    cfg = StyleConfig(ring_overrides={"0-1-2": {"visible": False, "opacity": 0.7}})
    restored = StyleConfig()
    restored.update_from_dict(cfg.to_dict())
    assert restored.ring_overrides == {"0-1-2": {"visible": False, "opacity": 0.7}}


def test_ring_overrides_bad_value_becomes_empty():
    cfg = StyleConfig()
    cfg.update_from_dict({"ring_overrides": "junk"})
    assert cfg.ring_overrides == {}


def test_reset_defaults():
    cfg = StyleConfig(deformation_noise=0.9, material_preset="glass")
    cfg.reset_defaults()
    assert cfg == StyleConfig()


def test_bundled_presets_listed_and_loadable():
    presets = sc.list_presets()
    assert len(presets) >= 20
    assert "Classic Ball And Stick" in presets
    for name, path in presets.items():
        cfg = StyleConfig()
        assert sc.load_preset(cfg, path), name
        assert cfg.material_preset in sc.MATERIAL_PRESETS
        assert cfg.atom_shape in sc.ATOM_SHAPES
        assert cfg.bond_style in sc.BOND_STYLES
        assert cfg.scene_preset in sc.SCENE_PRESETS


def test_every_bundled_preset_generates_valid_script():
    from blender_export_pro import blender_codegen as bc

    atoms = [("C", (0.0, 0.0, 0.0)), ("N", (1.4, 0.0, 0.0))]
    bonds = [(0, 1, 3)]
    for name, path in sc.list_presets().items():
        cfg = StyleConfig()
        assert sc.load_preset(cfg, path), name
        script = bc.generate_script(atoms, bonds, cfg)
        compile(script, f"<preset:{name}>", "exec")


def test_every_material_preset_has_codegen_params():
    from blender_export_pro.blender_codegen import MATERIAL_PRESET_PARAMS

    assert set(sc.MATERIAL_PRESETS) == set(MATERIAL_PRESET_PARAMS)


def test_preset_save_and_load(tmp_path):
    cfg = StyleConfig(material_preset="metal", atom_jitter=0.25)
    path = str(tmp_path / "custom.json")
    assert sc.save_preset(cfg, path)

    other = StyleConfig()
    assert sc.load_preset(other, path)
    assert other.material_preset == "metal"
    assert other.atom_jitter == 0.25


def test_load_preset_bad_file(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{ not json", encoding="utf-8")
    cfg = StyleConfig()
    assert sc.load_preset(cfg, str(bad)) is False
    assert cfg == StyleConfig()


def test_settings_store_only_last_preset(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(sc, "settings_path", lambda: str(settings))

    sc.save_last_preset("Cute Cartoon")
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert data == {"last_preset": "Cute Cartoon"}   # never the full style


def test_load_config_applies_last_preset(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(sc, "settings_path", lambda: str(settings))

    preset = tmp_path / "my_style.json"
    preset.write_text(json.dumps({"bond_segments": 7}), encoding="utf-8")
    monkeypatch.setattr(sc, "list_presets",
                        lambda: {"My Style": str(preset)})

    sc.save_last_preset("My Style")
    loaded = sc.load_config()
    assert loaded.bond_segments == 7


def test_load_config_resets_to_defaults(tmp_path, monkeypatch):
    """A launch never restores tweaked settings — only project files do."""
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(sc, "settings_path", lambda: str(settings))

    # even a legacy full-config settings.json is ignored
    settings.write_text(json.dumps({"scene_preset": "dark",
                                    "bond_segments": 12}), encoding="utf-8")
    assert sc.load_config() == StyleConfig()


def test_load_config_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "settings_path", lambda: str(tmp_path / "nope.json"))
    assert sc.load_config() == StyleConfig()


# ----------------------------------------- settings of one molecule's atoms


def test_preset_file_carries_nothing_of_one_molecule(tmp_path):
    cfg = StyleConfig(material_preset="metal", atom_hidden={"3": True},
                      bond_hidden={"0-1": True}, styled_molecule="4:x",
                      atom_color_overrides={"1": "#FF0000"},
                      atom_overrides={"1": {"scale": 2.0}},
                      ring_overrides={"0-1-2": {"visible": False}},
                      render_output_path="picture.png")
    path = tmp_path / "custom.json"
    assert sc.save_preset(cfg, str(path))
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert not set(saved) & set(sc.NOT_IN_PRESETS)
    assert saved["material_preset"] == "metal"


def test_old_preset_file_does_not_touch_the_molecule(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"material_preset": "metal",
                                "atom_hidden": {"3": True},
                                "render_output_path": "other.png"}),
                    encoding="utf-8")
    cfg = StyleConfig(atom_hidden={"1": True}, render_output_path="mine.png")
    assert sc.load_preset(cfg, str(path))
    assert cfg.material_preset == "metal"
    assert cfg.atom_hidden == {"1": True}
    assert cfg.render_output_path == "mine.png"


def test_index_settings_are_left_out_for_other_atoms():
    ethanol, benzene = make_ethanol_like(), make_benzene_like()
    cfg = StyleConfig(atom_hidden={"1": True}, bond_radius=0.3)
    # a project from before the signature belongs to the first molecule
    assert sc.style_for_molecule(cfg, ethanol) is cfg
    assert cfg.styled_molecule == sc.molecule_signature(ethanol)

    other = sc.style_for_molecule(cfg, benzene)
    assert other.atom_hidden == {} and other.bond_radius == 0.3
    assert cfg.atom_hidden == {"1": True}      # back when the edit is undone
    assert sc.style_for_molecule(cfg, ethanol) is cfg


def test_deleted_atom_does_not_move_hidden_atoms_in_the_exports():
    from blender_export_pro import blender_codegen as bc

    cfg = StyleConfig(atom_hidden={"2": True})
    bc.generate_script_from_mol(make_ethanol_like(), cfg)
    smaller = FakeMol(symbols=["C", "O", "H"], bonds=[(0, 1, 1)],
                      coords=[(0, 0, 0), (1, 0, 0), (2, 0, 0)])
    script = bc.generate_script_from_mol(smaller, cfg)
    assert "'visible': False" not in script


def test_preset_leaves_nothing_of_the_one_before():
    presets = sc.list_presets()
    for name, path in presets.items():
        after, alone = StyleConfig(), StyleConfig()
        assert sc.load_preset(after, presets["Disco Party"])
        assert sc.load_preset(after, path)
        assert sc.load_preset(alone, path)
        assert after == alone, name


def test_preset_keeps_what_is_not_the_look():
    cfg = StyleConfig(render_samples=512, label_mode="symbol", hide_hydrogens=True,
                      collection_name="Mine", atom_hidden={"1": True},
                      material_preset="glass")
    assert sc.load_preset(cfg, sc.list_presets()["Metaball Blob"])
    assert (cfg.render_samples, cfg.label_mode, cfg.hide_hydrogens) == (512, "symbol", True)
    assert (cfg.collection_name, cfg.atom_hidden) == ("Mine", {"1": True})
    assert cfg.material_preset != "glass"
