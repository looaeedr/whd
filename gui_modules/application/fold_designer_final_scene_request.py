"""Build FinalScene display requests from the current application source.

Geometry and manufacturing results are owned by Engine; this module only
selects which resolved render data and marking projections to display.
"""
from dataclasses import replace

from ae_engine import manufacturing_api
from phase6_final_scene_view import build_wire_pull_committed_view_request


def build_final_scene_view_request(self, adapter_factory):
    """Compatibility delegate for final-scene request construction."""
    source = getattr(self, "_phase6_preview_source_result", None)
    if source is None:
        source = getattr(self, "_phase6_committed_source_result", None)
    if source is not None:
        key = self.designer_workspace.active_part
        if self._phase6_3d_display_mode == "assembly":
            panel = getattr(self, "_phase6_assembly_panel_owner", None)
            visible = panel.resolve_visibility(source.geometry.parts)[0] if panel is not None else None
        else:
            visible = (key,)
        return build_wire_pull_committed_view_request(
            source, self._phase6_committed_source_dimensions, visible,
        )
    request = adapter_factory(self).build_request()
    if request is None:
        return None
    visibility = getattr(self, "show_operator_marking_3d_var", None)
    if visibility is not None and not visibility.get():
        return replace(request, show_operator_marking=False)
    from gui_modules.application.physical_part_hole_editor import current_workspace_marking_source

    snapshot = current_workspace_marking_source(self)
    reader = getattr(self, "_phase6_marking_view_workspace_reader", None)
    current_workspace = reader() if callable(reader) else None
    resolve_geometry = getattr(self, "_phase6_resolve_manufacturing_geometry", None)
    if request.part_key == "assembly":
        assembly = request.render_data
        views = manufacturing_api.project_workspace_owner_marking_assembly_views(
            snapshot, assembly.assembly_parts, assembly.visible_part_keys, resolve_geometry=resolve_geometry,
            current_workspace=current_workspace,
        )
        if views:
            return replace(request, render_data=replace(assembly, owner_marking_views=views))
        return request
    render = manufacturing_api.project_workspace_owner_marking_display(
        snapshot, request.part_key, request.render_data,
        standalone_3d=True, resolve_geometry=resolve_geometry, current_workspace=current_workspace,
    )
    return request if render is request.render_data else replace(request, render_data=render)
