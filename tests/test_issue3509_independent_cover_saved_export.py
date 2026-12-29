"""Saved independent-cover DXF qualification failure and rollback."""
from hashlib import sha256

import pytest

from ae_engine import manufacturing_api as api
from phase6_project_file import PROJECT_SCHEMA, read_project, write_project
from test_issue3509_independent_cover_fixed_pairs import A, B, HOST, WIDE, WIDE_OPENINGS, _confirm, _covers, original


def test_saved_independent_pair_writer_fail_closed(tmp_path, original, monkeypatch):
    """Rehashed invalid geometry still fails; failed stages preserve actual files."""
    import json
    import os
    from pathlib import Path
    from ae_engine import manufacturing_export
    from ae_engine.cabinet_types.wire_pull_folded_cover_project import _digest
    from ae_engine.cabinet_types.wire_pull_independent_cover_project import RECORD, KEY

    base = api.edit_wire_pull_left_split_openings_source(original, identity=HOST,
        openings=WIDE_OPENINGS, expected_snapshot=original)
    both = _confirm(_confirm(_covers(base,WIDE),'slice-a',A),'slice-b',B,first_rotation_deg=90)
    project = tmp_path/'pairs.p6fold'
    write_project(project, {'schema':PROJECT_SCHEMA,'snapshot':both})
    raw = project.read_bytes()
    digest = sha256(raw).hexdigest()
    out = tmp_path/'formal'
    api.save_wire_pull_saved_project_dxf(project,out,expected_source_sha256=digest)
    witness = {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in out.iterdir()}
    assert len(witness) == 6
    def unchanged():
        assert {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in out.iterdir()} == witness
    # Edit persisted bytes, not a GUI candidate or caller-supplied scene. Rehash
    # the invalid record to exercise the canonical geometric owner as well.
    def invalid(name, mutate, match, reseal=True):
        payload = json.loads(raw)
        record = payload['snapshot'][KEY][RECORD]
        mutate(record)
        if reseal:
            record['record_sha256'] = _digest({k:v for k,v in record.items() if k!='record_sha256'})
        p = tmp_path/(name+'.p6fold')
        p.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        with pytest.raises(ValueError,match=match):
            api.save_wire_pull_saved_project_dxf(p,out,overwrite=True,
                expected_source_sha256=sha256(p.read_bytes()).hexdigest())
        unchanged()
        print(name,'rejected; old bytes/mtime unchanged',flush=True)
    invalid('penetration',lambda r:r['placements'][0][1].__setitem__(2,101),'PAIR_PENETRATION')
    def swap_openings(record):
        a,b = record['placements']
        a[0],b[0] = b[0],a[0]
        # Preserve canonical row order so the real aperture geometry gate runs.
        record['placements'].reverse()
    invalid('swap_opening',swap_openings,'OPENING_MISMATCH|OTHER_OPENING_INTERSECTION')
    invalid('foreign_opening',lambda r:r['placements'][0].__setitem__(0,'missing'),'OPENING_IDS_CHANGED')
    invalid('joint_injection',lambda r:r.__setitem__('joint',{'subject':'head','target':'lid'}),'SOURCE|RECORD|SCHEMA|FIELDS|INVALID')
    invalid('wrong_screw_opening',lambda r:r['ordinary_fixed_pairs'][0].__setitem__(0,'missing'),'OPENING_IDS_CHANGED')
    invalid('narrow_contact',lambda r:r['ordinary_fixed_pairs'][0][1].__setitem__(0,31),'CONFLICT|CONTACT_INSUFFICIENT')
    invalid('record_drift',lambda r:r['placements'][0][1].__setitem__(0,31),'SOURCE_CHANGED',reseal=False)
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
        api.save_wire_pull_saved_project_dxf(project,out,overwrite=True,expected_source_sha256='0'*64)
    unchanged()
    # Fail after the first real staged file. Existing atomic sink must leave
    # all old output files (including mtime) intact and remove the stage.
    real_save = manufacturing_export.save_part_render_data_dxf
    staged = []
    def fail_second(*args,**kwargs):
        if staged:
            raise OSError('test staged writer failure')
        result = real_save(*args,**kwargs)
        staged.append(result)
        return result
    with monkeypatch.context() as patch:
        patch.setattr(manufacturing_export,'save_part_render_data_dxf',fail_second)
        with pytest.raises(OSError,match='test staged writer failure'):
            api.save_wire_pull_saved_project_dxf(project,out,overwrite=True,expected_source_sha256=digest)
    assert len(staged)==1
    unchanged()
    # Alter the saved project after an actual destination was atomically
    # published. The unchanged writer must roll back the entire batch.
    real_replace = os.replace
    published = []
    def drift_after_move(source,destination):
        real_replace(source,destination)
        dst = Path(destination)
        if dst.parent==out and dst.suffix=='.dxf' and not published:
            published.append(dst)
            project.write_bytes(raw+b'\n')
    with monkeypatch.context() as patch:
        patch.setattr(os,'replace',drift_after_move)
        with pytest.raises(ValueError,match='WIRE_PULL_SAVED_SOURCE_CHANGED'):
            api.save_wire_pull_saved_project_dxf(project,out,overwrite=True,expected_source_sha256=digest)
    assert published
    unchanged()
    assert read_project(project)['snapshot']==both
    print('staged failure and late drift rollback: six real files preserved',flush=True)


def test_saved_independent_cover_windows_name_collision(tmp_path, original):
    # Two legal, geometrically distinct opening IDs which alias on Windows.
    ids = ('slice-a','SLICE-A')
    base = api.edit_wire_pull_left_split_openings_source(original,identity=HOST,
        openings=tuple((key,row[1]) for key,row in zip(ids,WIDE_OPENINGS)),expected_snapshot=original)
    covers = _covers(base,tuple((key,*row[1:]) for key,row in zip(ids,WIDE)))
    both = _confirm(_confirm(covers,ids[0],A),ids[1],B)
    p = tmp_path/'collision.p6fold';write_project(p,{'schema':PROJECT_SCHEMA,'snapshot':both})
    out = tmp_path/'formal'
    with pytest.raises(ValueError,match='WIRE_PULL_SAVED_DXF_NAME_CONFLICT'):
        api.save_wire_pull_saved_project_dxf(p,out,expected_source_sha256=sha256(p.read_bytes()).hexdigest())
    assert not out.exists()
