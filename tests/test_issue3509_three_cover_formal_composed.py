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
