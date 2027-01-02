"""Both endcap overlays use one verified composed DXF on explicit confirmation."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import ezdxf
import pytest

from ae_engine import WirePullBoxSpec, manufacturing_api as api
from ae_engine.cabinet_types.wire_pull_head_tail_flat_cover_project import _digest
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project


def test_dual_endcap_explicit_confirm_replays_and_writes_one_dxf(tmp_path):
    confirm = api.confirm_wire_pull_dual_endcap_fastener_manufacturing_source
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_head_opening(proposal, flat_bounds=(90, 70, 150, 110))
    proposal = api.set_wire_pull_tail_opening(proposal, flat_bounds=(95, 65, 150, 105))
    project = api.build_wire_pull_project_snapshot(spec, proposal)
    identities = (('head', 'outer'), ('tail', 'outer'))
    for identity in identities:
        project = api.edit_wire_pull_head_tail_flat_cover_source(
            project, expected_snapshot=project, identity=identity, enabled=True,
        )
    _, before = api.project_wire_pull_head_tail_flat_cover_source(project)
    bands = {c.identity: dict(band_id=c.identity[0],
              band_polygon_uv=((90, 115), (365, 115), (365, 145), (90, 145)),
              centerline_uv=((100, 130), (355, 130)), overlay_joint=c.geometry.joints[-1].to_dict())
             for c in before.cover_checks}
    checked = api.confirm_wire_pull_dual_endcap_fastener_check_source(
        project, expected_snapshot=project, bands=bands,
    )

    def save(name, snapshot):
        return Path(write_project(tmp_path / name, {'schema': PROJECT_SCHEMA, 'snapshot': snapshot}))

    checked_path = save('checked.p6fold', checked)
    checked_payload = read_project(checked_path)['snapshot']
    checked_digest = sha256(checked_path.read_bytes()).hexdigest()
    output = tmp_path / 'confirmed.dxf'
    with pytest.raises(ValueError, match='CONFIRMATION_REQUIRED'):
        confirm(checked_payload, expected_snapshot=checked_payload, identities=identities,
                manufacturing_confirmed=1)
    with pytest.raises(ValueError, match='FACE_REQUIRED'):
        confirm(checked_payload, expected_snapshot=checked_payload, identities=(identities[0],),
                manufacturing_confirmed=True)
    manufacturing = confirm(checked_payload, expected_snapshot=checked_payload, identities=identities,
                            manufacturing_confirmed=True)
    path = save('manufacturing.p6fold', manufacturing)
    reopened = read_project(path)['snapshot']
    assert reopened == manufacturing
    digest = sha256(path.read_bytes()).hexdigest()
    result = api.inspect_wire_pull_saved_export(path, expected_snapshot=reopened)
    assert result.composed_output and result.manufacturing_blocker is None
    assert result.part_keys == ('box_body', 'head', 'tail', 'lid', 'head_flat_cover', 'tail_flat_cover')
    # The common API must reflect the same already-qualified saved source.
    _, dedicated, _, _ = api.project_wire_pull_dual_endcap_fastener_workspace(reopened)
    common = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=reopened),
    )
    assert common.geometry == dedicated.geometry
    assert common.diagnostics.warnings == dedicated.diagnostics.warnings == ()
    with pytest.raises(ValueError, match='DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=checked_payload),
        )
    api.save_wire_pull_saved_project_composed_dxf(path, output, expected_source_sha256=digest)
    dx = ezdxf.readfile(output)
    assert dx.units == 4 and not dx.audit().has_errors
    assert len(tuple(tmp_path.glob('*.dxf'))) == 1

    existing = output.read_bytes(), output.stat().st_mtime_ns
    with pytest.raises(ValueError, match='DUAL_ENDCAP_FASTENER_CUT_CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(
            checked_path, output, expected_source_sha256=checked_digest, overwrite=True,
        )
    forged = deepcopy(reopened)
    row = forged['wire_pull_standard']['head_tail_dual_fastener_manufacturing']
    row['confirmed_check_sha256'] = '0' * 64
    row['record_sha256'] = _digest({k: v for k, v in row.items() if k != 'record_sha256'})
    with pytest.raises(ValueError, match='MANUFACTURING_SOURCE_CHANGED'):
        save(path.name, forged)
    with pytest.raises(ValueError, match='MANUFACTURING_SOURCE_CHANGED'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=forged),
        )
    assert sha256(path.read_bytes()).hexdigest() == digest
    assert (output.read_bytes(), output.stat().st_mtime_ns) == existing
    assert api.withdraw_wire_pull_dual_endcap_fastener_manufacturing_source(
        reopened, expected_snapshot=reopened,
    ) == checked_payload


def test_dual_endcap_defaults_preserve_check_and_existing_manufacturing(tmp_path):
    from gui_modules.project_actions import _source_view_result

    # Use the same actual two-opening source from the existing composed writer.
    spec = WirePullBoxSpec(637, 411, 223, 3)
    proposal = api.propose_wire_pull_holes(spec)
    proposal = api.set_wire_pull_head_opening(proposal, flat_bounds=(90, 70, 150, 110))
    proposal = api.set_wire_pull_tail_opening(proposal, flat_bounds=(95, 65, 150, 105))
    dual = api.build_wire_pull_project_snapshot(spec, proposal)
    identities = (('head', 'outer'), ('tail', 'outer'))
    for identity in identities:
        dual = api.edit_wire_pull_head_tail_flat_cover_source(
            dual, expected_snapshot=dual, identity=identity, enabled=True,
        )
    _, before = api.project_wire_pull_head_tail_flat_cover_source(dual)
    bands = {c.identity: dict(band_id=c.identity[0],
              band_polygon_uv=((90, 115), (365, 115), (365, 145), (90, 145)),
              centerline_uv=((100, 130), (355, 130)), overlay_joint=c.geometry.joints[-1].to_dict())
             for c in before.cover_checks}
    checked = api.confirm_wire_pull_dual_endcap_fastener_check_source(
        dual, expected_snapshot=dual, bands=bands,
    )
    formal = api.confirm_wire_pull_dual_endcap_fastener_manufacturing_source(
        checked, expected_snapshot=checked, identities=identities, manufacturing_confirmed=True,
    )
    defaults = dict(dual['wire_pull_standard']['options']['defaults'], anchor_near=110.)
    faces = (('lid', 'outer'),)
    output = tmp_path / 'actual-composed.dxf'
    # Preserve the original approved source's true output before either CHECK.
    original = write_project(tmp_path / 'formal-before.p6fold',
                             {'schema': PROJECT_SCHEMA, 'snapshot': formal})
    api.save_wire_pull_saved_project_composed_dxf(
        original, output, expected_source_sha256=sha256(original.read_bytes()).hexdigest(),
    )
    witness = output.read_bytes(), output.stat().st_mtime_ns
    first_doc = ezdxf.readfile(output)
    assert first_doc.units == 4 and not first_doc.audit().errors

    for source in (dual, checked, formal):
        row = source['wire_pull_standard']
        version = row['version']
        assert api.supports_wire_pull_hole_defaults_source(source)
        proposal, candidate = api.propose_wire_pull_hole_defaults(
            source, expected_snapshot=source, defaults=defaults, anchor_faces=faces,
        )
        new_row = candidate['wire_pull_standard']
        assert new_row['version'] == version
        assert new_row['options']['defaults']['anchor_near'] == 110.
        assert [(m.part_key, m.face_id) for m in proposal.members if m.kind == 'anchor'] == [('lid', 'outer')] * 4
        for key in ('spec', 'manual', 'overrides', 'additions', 'removed', 'sizes'):
            assert new_row[key] == row[key]
        for record in ('head_tail_flat_covers', 'head_tail_dual_fastener_check',
                       'head_tail_dual_fastener_manufacturing'):
            if record not in row:
                continue
            if record == 'head_tail_flat_covers':
                fields = ('identity', 'host_identity', 'cover_identity', 'form', 'thickness_mm', 'joint')
                assert [{k: r[k] for k in fields} for r in new_row[record]['covers']] == [
                    {k: r[k] for k in fields} for r in row[record]['covers']]
            else:
                hashes = {'base_sha256', 'confirmed_check_sha256', 'record_sha256'}
                assert {k: v for k, v in new_row[record].items() if k not in hashes} == {
                    k: v for k, v in row[record].items() if k not in hashes}
        path = write_project(tmp_path / f'edited-{version}.p6fold',
                             {'schema': PROJECT_SCHEMA, 'snapshot': candidate})
        assert read_project(path)['snapshot'] == candidate
        old_view, old_dimensions = _source_view_result(None, source)
        new_view, new_dimensions = _source_view_result(None, candidate)
        assert old_dimensions == new_dimensions == (637, 417, 223, 3)
        assert old_view.geometry.joints == new_view.geometry.joints
        assert old_view.diagnostics.warnings == new_view.diagnostics.warnings
        assert {part.part_key for part in old_view.geometry.parts
                if part.render_data.scene.primitives != new_view.geometry.part(part.part_key).render_data.scene.primitives} == {
                    'box_body', 'lid'}
        if version != 24:
            with pytest.raises(ValueError, match='CHECK_ONLY'):
                api.save_wire_pull_saved_project_composed_dxf(
                    path, output, expected_source_sha256=sha256(path.read_bytes()).hexdigest(), overwrite=True,
                )
            assert (output.read_bytes(), output.stat().st_mtime_ns) == witness
        else:
            receipt = api.inspect_wire_pull_saved_export(path, expected_snapshot=candidate)
            assert receipt.composed_output and receipt.manufacturing_blocker is None
            api.save_wire_pull_saved_project_composed_dxf(path, output, expected_source_sha256=receipt.source_sha256, overwrite=True)
            doc = ezdxf.readfile(output)
            assert doc.units == 4 and not doc.audit().errors
            assert len(tuple(tmp_path.glob('*.dxf'))) == 1

    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(formal, expected_snapshot={}, defaults=defaults)
    with pytest.raises(ValueError, match='MATERIAL_INSUFFICIENT'):
        api.propose_wire_pull_hole_defaults(dual, expected_snapshot=dual, defaults=defaults,
                                           anchor_faces=(('head', 'outer'),))
    forged = deepcopy(formal)
    record = forged['wire_pull_standard']['head_tail_dual_fastener_manufacturing']
    record['confirmed_check_sha256'] = '0'*64
    record['record_sha256'] = _digest({k: v for k, v in record.items() if k != 'record_sha256'})
    with pytest.raises(ValueError, match='MANUFACTURING_SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(forged, expected_snapshot=forged, defaults=defaults)
    assert read_project(original)['snapshot'] == formal
