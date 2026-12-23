"""Blender Export Pro — MoleditPy V4 plugin.

Adds a stylized/deformed Blender export: a live-preview 3D drawing style, a
tabbed configuration panel, and a self-contained bpy script generator.
MoleditPy never imports bpy; the output is a plain Python text file.
"""

import logging

from .style_config import STYLE_NAME, StyleConfig, load_config

PLUGIN_NAME = "Blender Export Pro"
# Must stay a literal string: the host's Plugin Manager AST-parses this file
# and only picks up constant assignments (Name references read as "Unknown").
PLUGIN_VERSION = "2.1.0"
__version__ = PLUGIN_VERSION
PLUGIN_AUTHOR = "HiroYokoyama"
PLUGIN_DESCRIPTION = (
    "Stylized/deformed Blender export: cartoon, low-poly, glass, clay and "
    "custom styles with a live 3D preview and one-click bpy script generation."
)
PLUGIN_CATEGORY = "Visualization"
PLUGIN_TAGS = ["Visualization"]
PLUGIN_DEPENDENCIES = []
PLUGIN_SUPPORTED_MOLEDITPY_VERSION = ">=5.0.0, <6.0.0"

STANDARD_STYLE = "ball_and_stick"

_context = None
_style: StyleConfig = StyleConfig()


def initialize(context) -> None:
    """Plugin entry point."""
    global _context, _style
    _context = context
    _style = load_config()
    _take_over_old_panel(context)

    context.add_menu_action(
        "Extensions/Blender Export Pro…", lambda: open_panel(context))
    context.register_3d_style(STYLE_NAME, _draw_preview)
    context.add_export_action(
        "Export to Blender Script (.py)…", lambda: quick_export(context))
    context.add_export_action(
        "Export to 3D Model (.glb / .usda)…", lambda: quick_export_mesh(context))

    context.register_save_handler(_save_style)
    context.register_load_handler(_load_style)
    context.register_document_reset_handler(_reset_style)


def _take_over_old_panel(context) -> None:
    """After a plugin reload: keep the style, drop the panel made before it.

    The host keeps plugin windows across a reload. The old panel edits and
    exports a StyleConfig that nothing else uses any more, so it would ignore
    every project opened from now on.
    """
    old = context.get_window("panel")
    if old is None:
        return
    try:
        data = old._cfg.to_dict()
        if not isinstance(data, dict):
            return
        _style.update_from_dict(data)
        if old._cfg.is_touched():
            _style.mark_touched()
        context.register_window("panel", None)
        old.hide()
        old.deleteLater()
    except Exception:
        logging.exception("BlenderExportPro: could not replace the old panel")


def _save_style():
    """Serialize into the project only once the style has been touched.

    An untouched plugin (the user never opened the panel or changed anything)
    returns None instead of a full ~70-field style blob, so projects that never
    used Blender Export Pro don't carry its settings in every .pmeprj.
    """
    return _style.to_dict() if _style.is_touched() else None


def _load_style(data) -> None:
    """Restore a saved style and mark it touched so re-saving keeps it."""
    _style.update_from_dict(data)
    if isinstance(data, dict) and data:
        _style.mark_touched()
    _refresh_panel()


def _reset_style() -> None:
    """File > New: the style of a fresh start (last preset), in the panel too."""
    load_config(_style)
    _refresh_panel()


def _refresh_panel() -> None:
    """Make an already created panel (visible or hidden) show the live style."""
    win = _context.get_window("panel") if _context is not None else None
    if win is None:
        return
    try:
        win.refresh_from_config()
    except Exception:
        logging.exception("BlenderExportPro: panel refresh failed")


def get_style() -> StyleConfig:
    """The live, shared StyleConfig instance."""
    return _style


def _draw_preview(mw, mol) -> None:
    from .preview_style import draw_preview_style
    draw_preview_style(mw, mol, _style)


def _get_view_3d_manager(context):
    mw = context.get_main_window()
    return getattr(mw, "view_3d_manager", None)


# Display labels of the app's built-in styles in the 3D Style menu.
_STANDARD_STYLE_LABELS = {
    "ball_and_stick": "Ball & Stick",
    "cpk": "CPK (Space-filling)",
    "wireframe": "Wireframe",
    "stick": "Stick",
}


def sync_style_menu(context, style_name: str) -> None:
    """Check the matching entry in the app's 3D Style menu.

    set_3d_style() changes the style but not the menu's checked action, so
    switching from the plugin would leave the menu stale.
    """
    mw = context.get_main_window()
    try:
        menu = mw.init_manager.style_button.menu()
    except AttributeError:
        return
    if menu is None:
        return
    label = _STANDARD_STYLE_LABELS.get(style_name, style_name)
    try:
        for action in menu.actions():
            if action.isCheckable():
                action.setChecked(action.text() == label)
    except Exception:
        logging.exception("BlenderExportPro: style menu sync failed")


def activate_preview_style(context) -> bool:
    """Switch the 3D view to the plugin's preview style. Returns success."""
    v3d = _get_view_3d_manager(context)
    if v3d is None or not hasattr(v3d, "set_3d_style"):
        context.show_status_message(
            "Blender Export Pro: 3D view is not available.", 4000)
        return False
    v3d.set_3d_style(STYLE_NAME)
    sync_style_menu(context, STYLE_NAME)
    return True


def activate_standard_style(context) -> bool:
    """Switch the 3D view back to the standard ball-and-stick style."""
    v3d = _get_view_3d_manager(context)
    if v3d is None or not hasattr(v3d, "set_3d_style"):
        return False
    v3d.set_3d_style(STANDARD_STYLE)
    sync_style_menu(context, STANDARD_STYLE)
    return True


def is_preview_style_active(context) -> bool:
    """True when the 3D view is currently using the preview style."""
    v3d = _get_view_3d_manager(context)
    return getattr(v3d, "current_3d_style", None) == STYLE_NAME


def open_panel(context) -> None:
    """Show the config dialog (hide-on-close singleton)."""
    win = context.get_window("panel")
    if win is not None:
        _refresh_panel()  # style and molecule may have changed while hidden
        try:
            win.show()
            win.raise_()
            win.activateWindow()
            return
        except RuntimeError:
            logging.warning("BlenderExportPro: stale dialog, recreating.")

    from .dialog import BlenderExportDialog
    win = BlenderExportDialog(context.get_main_window(), context, _style)
    context.register_window("panel", win)
    win.show()


def quick_export(context) -> None:
    """Export menu action: generate a script with the current style."""
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from .blender_codegen import generate_script_from_mol

    mw = context.get_main_window()
    mol = context.current_molecule
    if mol is None:
        context.show_status_message(
            "Blender Export Pro: no molecule with 3D coordinates.", 4000)
        return
    try:
        script = generate_script_from_mol(mol, _style)
    except Exception as exc:
        logging.exception("BlenderExportPro: codegen failed")
        QMessageBox.critical(mw, "Blender Export Pro",
                             f"Script generation failed:\n{exc}")
        return

    path, _ = QFileDialog.getSaveFileName(
        mw, "Save Blender Script", "molecule_blender.py",
        "Blender Python script (*.py)")
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(script)
    except OSError as exc:
        logging.exception("BlenderExportPro: write failed")
        QMessageBox.critical(mw, "Blender Export Pro",
                             f"Could not write file:\n{exc}")
        return

    context.show_status_message("Blender script exported.", 4000)


def ask_mesh_path(parent) -> str:
    """Save dialog for a 3D model; '' when cancelled."""
    import os

    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from .mesh_export import FILE_FILTER, SUGGESTED_NAME, mesh_output_path

    chosen, selected_filter = QFileDialog.getSaveFileName(
        parent, "Save 3D Model", SUGGESTED_NAME, FILE_FILTER)
    if not chosen:
        return ""
    path = mesh_output_path(chosen, selected_filter)
    # The save dialog asked only about the name as it was typed.
    if path != chosen and os.path.exists(path):
        answer = QMessageBox.question(
            parent, PLUGIN_NAME,
            f"{os.path.basename(path)} already exists.\n"
            "Do you want to replace it?")
        if answer != QMessageBox.StandardButton.Yes:
            return ""
    return path


def quick_export_mesh(context) -> None:
    """Export menu action: write a Blender-free .glb / .usda 3D model."""
    from PySide6.QtWidgets import QMessageBox

    from .mesh_export import export_mesh_file, export_message

    mw = context.get_main_window()
    mol = context.current_molecule
    if mol is None:
        context.show_status_message(
            "Blender Export Pro: no molecule with 3D coordinates.", 4000)
        return

    path = ask_mesh_path(mw)
    if not path:
        return
    try:
        export_mesh_file(mol, _style, path)
    except Exception as exc:
        logging.exception("BlenderExportPro: mesh export failed")
        QMessageBox.critical(mw, "Blender Export Pro",
                             f"3D model export failed:\n{exc}")
        return

    context.show_status_message(export_message(_style, path), 8000)
