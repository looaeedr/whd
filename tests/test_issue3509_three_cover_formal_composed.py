"""Formal three-seat source uses the saved single-file writer."""
from copy import deepcopy
from hashlib import sha256

import ezdxf
import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from tests.test_issue3509_three_cover_fixed_pair_project import HOST, IDS, PAIRS, source


def test_three_cover_confirmed_composed_writer(tmp_path, source):
    original, _ = source
    check = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
        original,expected_snapshot=original,identity=HOST,pair_rows=PAIRS)
    before = write_project(tmp_path/'check-v21.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':check})
    output = tmp_path/'three-covers.dxf'
    confirm=api.confirm_wire_pull_three_independent_cover_manufacturing_source
    with pytest.raises(ValueError,match='CONFIRMATION_REQUIRED'):
        confirm(check,expected_snapshot=check,identity=HOST,manufacturing_confirmed=False)
    formal=confirm(check,expected_snapshot=check,identity=HOST,manufacturing_confirmed=True)
    project=write_project(tmp_path/'formal-v22.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':formal})
    formal_from_disk=read_project(project)['snapshot']
    assert formal_from_disk==formal and formal['wire_pull_standard']['version']==22
    receipt=api.inspect_wire_pull_saved_export(project,expected_snapshot=formal_from_disk)
    assert receipt.manufacturing_blocker is None and receipt.composed_output is True
    assert receipt.part_keys == ('box_body','head','tail','lid',*('left_independent_cover:'+i for i in IDS))
    _, dedicated, _ = api.project_wire_pull_three_independent_covers_workspace(formal_from_disk)
    common = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=formal_from_disk),
    )
    assert common.geometry == dedicated.geometry
    assert common.diagnostics == dedicated.diagnostics
    assert common.diagnostics.warnings == ('WIRE_PULL_LEFT_INDEPENDENT_COVERS_SAVED_EXPORT_REQUIRES_VALIDATION',)
    assert api.wire_pull_three_independent_cover_selection_part(
        formal_from_disk, common.geometry, ('left_independent_cover', IDS[0]),
    ) == 'left_independent_cover:' + IDS[0]
    with pytest.raises(ValueError, match='FIXED_PAIRS_CHECK_ONLY'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=check),
        )
    wrong_version = deepcopy(formal_from_disk)
    wrong_version['wire_pull_standard']['version'] = 22.0
    with pytest.raises(ValueError, match='WORKSPACE_UNSUPPORTED'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=wrong_version),
        )
    result=api.save_wire_pull_saved_project_composed_dxf(project,output,expected_source_sha256=receipt.source_sha256)
    assert result.path == str(output) and len(result.sheets)==7
    doc=ezdxf.readfile(output)
    assert doc.header['$INSUNITS']==4 and not doc.audit().errors
    assert {entity.dxf.layer.upper() for entity in doc.modelspace()} >= {'CUTTING','BEND','MARKING'}
    assert list(tmp_path.glob('*.dxf'))==[output]
    old=(output.read_bytes(),output.stat().st_mtime_ns)
    with pytest.raises(ValueError,match='COMPOSED_DXF_REQUIRED'):
        api.save_wire_pull_saved_project_dxf(project,tmp_path/'split',expected_source_sha256=receipt.source_sha256)
    assert not (tmp_path/'split').exists()
    with pytest.raises(ValueError,match='FIXED_PAIRS_CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(before,output,overwrite=True,
            expected_source_sha256=sha256(before.read_bytes()).hexdigest())
    tampered=deepcopy(formal); tampered['wire_pull_standard']['left_three_independent_cover_manufacturing']['form']='unknown'
    with pytest.raises(ValueError,match='MANUFACTURING_SOURCE_CHANGED'):
        write_project(tmp_path/'bad.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':tampered})
    with pytest.raises(ValueError, match='MANUFACTURING_SOURCE_CHANGED'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=tampered),
        )
    raw=project.read_bytes()
    def drift():
        project.write_bytes(raw+b'\n')
    with pytest.raises(ValueError,match='SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_composed_dxf(project,output,overwrite=True,
            expected_source_sha256=receipt.source_sha256,pre_commit_guard=drift)
    assert (output.read_bytes(),output.stat().st_mtime_ns)==old
    assert api.withdraw_wire_pull_three_independent_cover_manufacturing_source(
        formal,expected_snapshot=formal)==check


def _anchored_three_sources():
    from dataclasses import replace
    from tests.test_issue3509_three_cover_fixed_pair_project import OPENINGS, PLACEMENTS, _source

    spec, proposal, _, _ = _source()
    proposal = api.propose_wire_pull_holes(spec, replace(proposal.options, anchor=True), manual=proposal.manual)
    base = api.build_wire_pull_project_snapshot(spec, api.set_wire_pull_left_split_openings(proposal, openings=OPENINGS))
    three = api.confirm_wire_pull_three_independent_covers_check_source(
        base, expected_snapshot=base, identity=HOST, placements=PLACEMENTS)
    checked = api.confirm_wire_pull_three_independent_cover_fixed_pairs_check_source(
        three, expected_snapshot=three, identity=HOST, pair_rows=PAIRS)
    formal = api.confirm_wire_pull_three_independent_cover_manufacturing_source(
        checked, expected_snapshot=checked, identity=HOST, manufacturing_confirmed=True)
    withdrawn = api.confirm_wire_pull_three_independent_cover_manufacturing_withdrawal(
        formal, expected_snapshot=formal, opening_id=IDS[1], withdrawal_confirmed=True)
    return three, checked, formal, withdrawn


def test_three_cover_default_edit_preserves_original_pairs_and_withdrawal(tmp_path):
    from gui_modules.project_actions import _source_view_result
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest

    sources = _anchored_three_sources()
    for old in sources:
        v = old['wire_pull_standard']['version']
        defaults = dict(old['wire_pull_standard']['options']['defaults'], anchor_near=110.)
        before = write_project(tmp_path / f'before-{v}.p6fold',
                               {'schema': PROJECT_SCHEMA, 'snapshot': old})
        original = before.read_bytes()
        assert api.supports_wire_pull_hole_defaults_source(old)
        p, new = api.propose_wire_pull_hole_defaults(
            old, expected_snapshot=old, defaults=defaults, anchor_faces=(('lid','outer'),))
        row = new['wire_pull_standard']
        assert row['version'] == v and row['options']['defaults']['anchor_near'] == 110.
        assert [(m.part_key, m.face_id) for m in p.members if m.kind == 'anchor'] == [('lid','outer')]*4
        for key in ('spec','manual','overrides','additions','removed','sizes'):
            assert row[key] == old['wire_pull_standard'][key]
        after = write_project(tmp_path / f'after-{v}.p6fold', {'schema': PROJECT_SCHEMA, 'snapshot': new})
        assert read_project(after)['snapshot'] == new
        view0, bounds0 = _source_view_result(None, old)
        view1, bounds1 = _source_view_result(None, new)
        assert bounds0 == bounds1 and view0.geometry.joints == view1.geometry.joints
        assert view0.diagnostics.warnings == view1.diagnostics.warnings
        assert {part.part_key for part in view0.geometry.parts
                if part.render_data.scene.primitives != view1.geometry.part(part.part_key).render_data.scene.primitives} == {'box_body','lid'}
        if v in (22,27):
            for path in (before, after):
                receipt = api.inspect_wire_pull_saved_export(path)
                assert receipt.composed_output and receipt.manufacturing_blocker is None
                output = tmp_path / (path.stem + '.dxf')
                result = api.save_wire_pull_saved_project_composed_dxf(path, output, expected_source_sha256=receipt.source_sha256)
                assert len(result.sheets) == (7 if v == 22 else 6)
                document = ezdxf.readfile(output)
                assert document.units == 4 and not document.audit().errors
        else:
            output = tmp_path / f'blocked-{v}.dxf'
            with pytest.raises(ValueError, match='CHECK_ONLY'):
                api.save_wire_pull_saved_project_composed_dxf(
                    after, output, expected_source_sha256=sha256(after.read_bytes()).hexdigest())
            assert not output.exists()
        assert before.read_bytes() == original

    old = sources[-1]
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(old, expected_snapshot={}, defaults=defaults)
    forged = deepcopy(old)
    record = forged['wire_pull_standard']['left_independent_cover_single_withdrawal']
    record['formal_source_sha256'] = '0'*64
    record['record_sha256'] = _digest({k:v for k,v in record.items() if k != 'record_sha256'})
    with pytest.raises(ValueError, match='WITHDRAWAL_SOURCE_CHANGED'):
        api.propose_wire_pull_hole_defaults(forged, expected_snapshot=forged, defaults=defaults)
