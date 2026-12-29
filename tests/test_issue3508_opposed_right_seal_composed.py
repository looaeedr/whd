from collections import Counter
from copy import deepcopy
from hashlib import sha256
import pytest
import ezdxf
from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA,read_project,write_project
from tests.test_issue3508_opposed_right_seal_check import _both, _checked_both


def test_confirmed_opposed_right_seal_composed(tmp_path):
    base=_both()
    check=_checked_both()
    old=write_project(tmp_path/'check.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':check})
    check=read_project(old)['snapshot']; old_sha=sha256(old.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match='CHECK_ONLY'):
        api.save_wire_pull_saved_project_composed_dxf(old,tmp_path/'out.dxf',expected_source_sha256=old_sha)
    confirm = api.confirm_wire_pull_opposed_right_seal_manufacturing_source
    for face, consent, code in (
        (('box_body', 'left'), True, 'FACE_REQUIRED'),
        (('box_body', 'right'), 1, 'CONFIRMATION_REQUIRED'),
    ):
        with pytest.raises(ValueError, match=code):
            confirm(check, expected_snapshot=check, identity=face, manufacturing_confirmed=consent)
    approved = dict(expected_snapshot=check, identity=('box_body','right'), manufacturing_confirmed=True)
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        confirm(check, **(approved | {'expected_snapshot': base}))
    confirmed = confirm(check, **approved)
    path=write_project(tmp_path/'confirmed.p6fold',{'schema':PROJECT_SCHEMA,'snapshot':confirmed})
    saved=read_project(path)['snapshot']; assert saved==confirmed
    receipt=api.inspect_wire_pull_saved_export(path,expected_snapshot=saved)
    assert receipt.composed_output and receipt.manufacturing_blocker is None and len(receipt.part_keys)==6
    _, dedicated, _, _ = api.project_wire_pull_opposed_right_seal_manufacturing_workspace(saved)
    common = api.resolve_manufacturing_request(
        api.ManufacturingResolveRequest(input_snapshot=saved),
    )
    assert common.geometry == dedicated.geometry
    assert common.diagnostics.warnings == dedicated.diagnostics.warnings == ()
    with pytest.raises(ValueError, match='CHECK_ONLY'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=check),
        )
    output = tmp_path/'out.dxf'
    api.save_wire_pull_saved_project_composed_dxf(path, output, expected_source_sha256=receipt.source_sha256)
    doc = ezdxf.readfile(output)
    assert doc.units == 4 and not doc.audit().has_errors
    assert list(tmp_path.glob('*.dxf')) == [output]
    assert {'left_flat_cover', 'right_flat_cover'} <= {item.plain_text() for item in doc.modelspace().query('MTEXT')}
    seal_diameters = Counter(round(circle.dxf.radius * 2., 4)
                             for circle in doc.modelspace().query('CIRCLE')
                             if circle.dxf.layer == 'CUTTING')
    assert seal_diameters[13.] >= 2 and seal_diameters[16.] >= 2
    path_state = (path.read_bytes(), path.stat().st_mtime_ns)
    output_state = (output.read_bytes(), output.stat().st_mtime_ns)
    with pytest.raises(ValueError, match='SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_composed_dxf(path, output, expected_source_sha256=old_sha, overwrite=True)
    forged = deepcopy(saved)
    forged['wire_pull_standard']['version'] = 29.0
    with pytest.raises(ValueError, match='PROJECT_REQUIRED'):
        write_project(path, {'schema': PROJECT_SCHEMA, 'snapshot': forged})
    with pytest.raises(ValueError, match='PROJECT_REQUIRED'):
        api.resolve_manufacturing_request(
            api.ManufacturingResolveRequest(input_snapshot=forged),
        )
    assert (path.read_bytes(), path.stat().st_mtime_ns) == path_state
    assert (output.read_bytes(), output.stat().st_mtime_ns) == output_state
    assert sha256(old.read_bytes()).hexdigest() == old_sha
    assert api.withdraw_wire_pull_opposed_right_seal_manufacturing_source(
        saved, expected_snapshot=saved) == check
