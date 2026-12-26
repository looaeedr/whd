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
