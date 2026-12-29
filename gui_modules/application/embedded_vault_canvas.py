"""Read-only adapter for the existing Vault 2D/3D assembly renderer."""
from dataclasses import dataclass

_VAULT_LABELS = {'box_body': '\u7bb1\u8eab', 'head': '\u5c01\u982d', 'tail': '\u5c01\u5c3e', 'door': '\u9580\u677f', 'base_plate': '\u5e95\u677f'}

@dataclass(frozen=True)
class VaultCanvasContext:
    """Cheap UI/source stamps supplied by the owner of the current render."""
    family: str
    mode: str
    project_epoch: int
    source_signature: str
    visibility_signature: tuple
    pending: bool = False


def select_vault_canvas_frame(frame, *, captured_context, current_context):
    """Return exact existing display references, never solve or mutate geometry."""
    if (not isinstance(captured_context, VaultCanvasContext)
            or not isinstance(current_context, VaultCanvasContext)
            or captured_context != current_context
            or current_context.family != '\u91d1\u5eab\u578b'
            or current_context.mode != 'assembly'
            or current_context.pending is not False
            or type(current_context.project_epoch) is not int
            or current_context.project_epoch < 0
            or not isinstance(current_context.source_signature, str)
            or not current_context.source_signature
            or not isinstance(current_context.visibility_signature, tuple)):
        raise ValueError('VAULT_CANVAS_SOURCE_OR_VIEW_CHANGED')
    if not isinstance(frame, tuple) or len(frame) != 3:
        raise ValueError('VAULT_CANVAS_FRAME_REQUIRED')
    request, native_rows, aux = frame
    bundle = getattr(request, 'render_data', None)
    if (getattr(request, 'part_key', None) != 'assembly'
            or aux != () or bundle is None
            or getattr(bundle, 'show_interference', False)
            or getattr(bundle, 'ignore_fixed_corner_relief', False)
            or getattr(bundle, 'selected_joint_id', None) is not None
            or getattr(bundle, 'joint_diagnostics', ())
            or getattr(bundle, 'warnings', ())
            or getattr(bundle, 'owner_marking_views', ())
            or getattr(request, 'receiving_collision_geometry', None) is not None
            or getattr(request, 'receiving_collision_identity', None) is not None):
        raise ValueError('VAULT_CANVAS_UNSUPPORTED_VIEW')
    visible = getattr(bundle, 'visible_part_keys', None)
    expected = {}
    for part in getattr(bundle, 'assembly_parts', ()) or ():
        key = part.part_key
        if visible is not None and key not in visible:
            continue
        data = part.render_data
        scene = getattr(data, 'scene', None)
        if (key not in _VAULT_LABELS or key in expected
                or getattr(data, 'pieces', ()) or not getattr(scene, 'primitives', ())):
            raise ValueError('VAULT_CANVAS_UNSUPPORTED_PART')
        expected[key] = scene
    if not isinstance(native_rows, tuple) or not native_rows:
        raise ValueError('VAULT_CANVAS_FRAME_REQUIRED')
    rows, seen = [], set()
    for row in native_rows:
        if not isinstance(row, tuple) or len(row) != 3:
            raise ValueError('VAULT_CANVAS_FRAME_REQUIRED')
        key, scene, triangles = row
        if (not isinstance(key, str) or key in seen or key not in expected
                or scene is not expected[key] or not isinstance(triangles, tuple) or not triangles):
            raise ValueError('VAULT_CANVAS_PART_FRAME_MISMATCH')
        seen.add(key)
        rows.append((key, _VAULT_LABELS[key], scene, triangles, True))
    if seen != expected.keys():
        raise ValueError('VAULT_CANVAS_PART_FRAME_MISMATCH')
    return tuple(rows)
