"""One explicit folded-cover pairing in a detached, non-manufacturing CHECK."""
from dataclasses import dataclass, replace
from math import isclose
from pathlib import Path

from ..assembly_geometry import diagnose_world_mesh_triangle_edge_incidence
from ..contracts import FoldProfileSegment, ResolvedManufacturingGeometry
from ..physical_sheet_features import with_physical_sheet_features
from ..sheetmetal_feature_core import CircleFeature, ProfileFeature
from .wire_pull_folded_cover_check import _folded_cover_mesh
from .wire_pull_folded_cover_project import _display_geometry, validate
from .wire_pull_holes import _face, _slot, confirm_topology
from .wire_pull_left_pair_check import _feature, _validate_overlay_pair
from .wire_pull_project import _side_flat_cover_contact_skins, restore_wire_pull_project_snapshot
from .wire_pull_saved_export import _read_project_file, _volume
from .wire_pull_topology import TOL, MountFace, _render, resolve

_PREFIX = 'WIRE_PULL_FOLDED_COVER_PAIR_'


@dataclass(frozen=True)
class FoldedCoverPairCheck:
    source_sha256: str
    group_id: str
    centers_world: tuple
    body: object
    cover_render: object
    cover_world_triangles: tuple
    geometry: ResolvedManufacturingGeometry
    warning: str = _PREFIX + 'CHECK_ONLY'


def propose(project_path, *, expected_source_sha256, identity, group_id, host_feature, cover_feature):
    if (type(expected_source_sha256) is not str or len(expected_source_sha256) != 64
            or any(c not in '0123456789abcdef' for c in expected_source_sha256)):
        raise ValueError('WIRE_PULL_SAVED_SOURCE_FINGERPRINT_REQUIRED')
    path = Path(project_path)
    digest, snapshot = _read_project_file(path, expected_source_sha256)
    check = _resolve_snapshot(snapshot, digest, identity=identity, group_id=group_id,
                              host_feature=host_feature, cover_feature=cover_feature)
    _read_project_file(path, digest)
    return check


def _resolve_snapshot(snapshot, digest, *, identity, group_id, host_feature, cover_feature,
                      authorized_joint=None):
    """Share physical resolution between detached and saved CHECK owners."""
    if identity != ('box_body', 'left') or not isinstance(group_id, str) or not group_id.strip():
        raise ValueError(_PREFIX + 'SOURCE_REQUIRED')
    # This CHECK admits only the existing PR-28 round-and-slot recipe,
    # explicitly authored; it does not pick a size or center for the caller.
    if (not isinstance(host_feature, CircleFeature) or host_feature.diameter != 5.3
            or not isinstance(cover_feature, ProfileFeature) or cover_feature.points != _slot(9.,13.)
            or type(cover_feature.rotation_deg) not in (int,float)
            or cover_feature.rotation_deg not in (0,90)):
        raise ValueError(_PREFIX + 'FEATURES_REQUIRED')
    raw = snapshot.get('wire_pull_standard', {})
    if type(raw.get('version')) is not int or raw['version'] != 8:
        raise ValueError(_PREFIX + 'SOURCE_REQUIRED')
    base, source = validate(snapshot)
    if authorized_joint is not None and authorized_joint != source.joint.to_dict():
        raise ValueError(_PREFIX + 'OVERLAY_JOINT_CHANGED')
    if source.host_identity != identity:
        raise ValueError(_PREFIX + 'SOURCE_REQUIRED')
    proposal, _ = restore_wire_pull_project_snapshot(base)
    stock = confirm_topology(proposal.spec, proposal, manual=proposal.manual)
    body = stock.part('box_body')
    face = _face(body, 'left')
    row = snapshot['wire_pull_standard']['folded_cover_check']
    profile = tuple(FoldProfileSegment(**item) for item in row['profile'])
    span, thickness = row['span'], row['thickness']
    fold_len, core_len = (r.length for r in profile)
    transverse = (FoldProfileSegment(span, phase6_key='span'),)
    old_render = _render(source.joint.subject_part, profile, span)
    # The replayed u_min hinge is the start of the unfolded core. Its
    # inner skin shares the host's datum; increasing flat U/V follows the host.
    cover_face = MountFace(
        source.joint.subject_part, 'core', (fold_len, 0., fold_len+core_len, span),
        source.edge_world[0], face.u_direction, face.v_direction, face.outward_normal)
    old_cover = replace(body, part_key=source.joint.subject_part, render_data=old_render,
                        world_triangles=source.cover_triangles)
    host_skin, cover_inner = _side_flat_cover_contact_skins(
        body, old_cover, face.world_origin[0], -1)
    features = (_feature(host_feature, group_id, 'left'), _feature(cover_feature, group_id, 'core'))
    centers, _ = _validate_overlay_pair(
        (body, old_cover), (face, cover_face), host_skin.intersection(cover_inner),
        features, (1, 2), _PREFIX)
    by_key = {part.part_key: part.render_data for part in stock.parts}
    by_key['box_body'] = with_physical_sheet_features('box_body', body.render_data, features[:1])
    cut = resolve(proposal.spec, render_transform=lambda key, _: by_key[key])
    new_body = cut.part('box_body')
    if (cut.joints != stock.joints or cut.outside_bounds != stock.outside_bounds
            or new_body.mounting_faces != body.mounting_faces
            or any(cut.part(k) != stock.part(k) for k in ('head','tail','lid'))):
        raise ValueError(_PREFIX + 'ASSEMBLY_CHANGED')
    new_render = with_physical_sheet_features(source.joint.subject_part, old_render, features[1:])
    new_cover = _folded_cover_mesh(new_render, profile, transverse, face, span, thickness,
                                   exact_material=True)
    for old, new, old_material, new_material, thick in (
            (body.world_triangles, new_body.world_triangles, body.render_data.material,
             new_body.render_data.material, proposal.spec.thickness),
            (old_cover.world_triangles, new_cover, old_render.material, new_render.material, thickness)):
        delta = old_material.area - new_material.area
        if (delta <= TOL or not diagnose_world_mesh_triangle_edge_incidence(new).edges_manifold_closed
                or not isclose(_volume(old) - _volume(new), delta*thick, rel_tol=1e-10, abs_tol=TOL)):
            raise ValueError(_PREFIX + 'THROUGH_MATERIAL_UNVERIFIED')
    geometry = _display_geometry(cut, source, row, new_render, new_cover)
    return FoldedCoverPairCheck(digest, group_id, centers, new_body, new_render, new_cover, geometry)
