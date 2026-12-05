# -*- coding: utf-8 -*-
"""Original selected-DXF action: all current Receiving Bays and exact sources."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import ezdxf
import pytest

from ae_engine.receiving_layout import (
    resize_receiving_bays, project_receiving_bay_legacy_aliases,
)
from ae_engine.receiving_csv_multibay_manufacturing import (
    export_current_receiving_multibay_dxf,
)
from tests.test_issue1502_single_button_full_csv_receiving_export import (
    _prepare,_flags,
)
from tests.test_issue1502_quantity_current_csv_full_batch import _geometry


def _multi():
    source,_=_prepare(False)
    source["active_mode"]="set_bay"
    # The _prepare fixture deliberately uses a compact in-memory source
    # alias ("S"/"B") for single-sheet tests. A true MULTI-Bay test must
    # start from the authentic canonical persisted layout with real dimensions,
    # stable IDs and adjacency joints; do not pass a fake one-Bay alias to
    # resize_receiving_bays or manufacture from it.
    from ae_engine.receiving_layout import new_receiving_layout
    single = new_receiving_layout(
        width=source["w"], height=source["h"], depth=source["d"],
    )
    single["sets"][0]["switch_brand"] = "士林"
    original = single["sets"][0]["bays"][0]
    original["nfb_config_submitted"] = True
    original["nfb_config"] = deepcopy(source["nfb_config"])
    source["receiving_layout"]=resize_receiving_bays(
        single,set_index=0,bay_count=2,
    )
    bays=source["receiving_layout"]["sets"][0]["bays"]
    assert [row["stable_id"] for row in bays]==[
        "receiving:set:1:bay:1","receiving:set:1:bay:2",
    ]
    # Appending a Bay intentionally resets copied NFB X confirmation.
    # Model an independently CONFIRMED second Bay from the same authorized
    # numeric CSV, with a different actual screw X. Never manufacture
    # the unconfirmed cloned Bay that resize_receiving_bays first creates.
    second=deepcopy(bays[0]["nfb_config"])
    second["holes"][0]["manual_x_mm"]+=25.
    bays[1]["nfb_config_submitted"]=True
    bays[1]["nfb_config"]=second
    return source


def _canonical_bay_body(source, si, bi):
    """Rebuild actual side-lock CUTTING from Engine-owned Set/Bay adjacency."""
    from ae_engine import manufacturing_api as api
    from ae_engine.contracts import ManufacturingContext
    bay = project_receiving_bay_legacy_aliases(
        source, set_index=si, bay_index=bi,
    )
    factory = dict(api.build_receiving_factory_confirmed_parts(
        {key: bay[key] for key in ("w", "h", "d", "t")},
        confirmation="fresh_family_confirmed",
    ))["box_body"]
    bound = api.bind_receiving_factory_box_body_to_bay(
        factory, source["receiving_layout"], set_index=si, bay_index=bi,
    )
    return api.build_box_body_structure_render_data(
        bound, ManufacturingContext(
            resource_root=Path(__file__).resolve().parents[1],
        ),
    )


def _source_geometry_with_bound_body(source, si, bi, geometry):
    physical = _canonical_bay_body(source, si, bi)
    return replace(geometry, parts=tuple(
        replace(part, render_data=physical)
        if part.part_key == "box_body" else part
        for part in geometry.parts
    ))


def _provider(source):
    calls=[]
    def provide(si,bi):
        calls.append((si,bi))
        snap=project_receiving_bay_legacy_aliases(
            source,set_index=si,bay_index=bi,
        )
        return _source_geometry_with_bound_body(source,si,bi,_geometry(snap))
    return provide,calls


def _run(source,out,*,provider=None,flags=None):
    real, calls = _provider(source)
    outputs=export_current_receiving_multibay_dxf(
        source,physical_bay_geometry_provider=provider or real,
        flags=flags or _flags(),output_dir=out,
    )
    return outputs,calls


def test_both_distinct_bays_one_atomic_export_with_exact_source_ear_side(tmp_path):
    source=_multi()
    exported,calls=_run(source,tmp_path)
    assert calls==[(0,0),(0,1)]
    names=tuple(Path(p).name for p in exported.values())
    assert len(names)==len(set(names))==len(list(tmp_path.glob("*.dxf")))
    assert len([name for name in names if "fixing_plate" in name])==4
    assert len([name for name in names if "base_plate" in name
                and "fixing_plate" not in name])==2
    assert len([name for name in names if "inner_door" in name
                and "panel" in name])==2
    pads=[name for name in names if "nfb_pad" in name]
    assert len(pads)==2  # each real Bay contributes its own source-verified PAD
    assert len(set(pads))==2
    for name in pads:
        msp=ezdxf.readfile(tmp_path/name).modelspace()
        assert sum(e.dxf.layer=="BEND" for e in msp)==2
        assert sum(e.dxf.layer=="CUTTING" for e in msp)==5
    assert len([name for name in names if "left_side" in name])==2
    assert len([name for name in names if "right_side" in name])==2
    for name in names:
        ezdxf.readfile(tmp_path/name)
    for name in names:
        if "fixing_plate" in name:
            elements=ezdxf.readfile(tmp_path/name).modelspace()
            assert len([e for e in elements if e.dxf.layer=="BEND"])==1
            assert len([e for e in elements if e.dxftype()=="LWPOLYLINE"
                        and e.closed and e.dxf.layer=="CUTTING"])==5


def test_second_bay_may_not_borrow_first_bay_csv_finalscene(tmp_path):
    source=_multi()
    valid, _calls = _provider(source)
    first = valid(0, 0)
    def stale(_si,_bi):
        return first
    with pytest.raises(ValueError,match="ACTUAL_FINALSCENE_SOURCE_DRIFT|SIDE_LOCK_TOPOLOGY_MISMATCH"):
        _run(source,tmp_path/"out",provider=stale)
    assert not (tmp_path/"out").exists()


def test_missing_second_bay_base_refuses_all_dxfs(tmp_path):
    source=_multi()
    provider,_=_provider(source)
    def absent(si,bi):
        scene=provider(si,bi)
        if bi==1:
            scene=replace(scene,parts=tuple(p for p in scene.parts
                if p.part_key!="base_plate"))
        return scene
    with pytest.raises(ValueError,match="BASE|PHYSICAL"):
        _run(source,tmp_path/"none",provider=absent)
    assert not (tmp_path/"none").exists()


def test_second_dxf_reopen_failure_rolls_back_all_bays(tmp_path,monkeypatch):
    import ae_engine.receiving_csv_multibay_manufacturing as module
    actual=module.verify_saved_part_render_data_dxf
    calls={"n":0}
    def fail_second(render,path):
        calls["n"]+=1
        if calls["n"]==2:
            return SimpleNamespace(ok=False)
        return actual(render,path)
    monkeypatch.setattr(module,"verify_saved_part_render_data_dxf",fail_second)
    with pytest.raises(ValueError,match="SAVED_DXF_ROUNDTRIP_FAILED"):
        _run(_multi(),tmp_path/"output")
    assert calls["n"]==2
    assert not list((tmp_path/"output").glob("*.dxf"))


def test_original_main_operator_action_not_extra_dxf_button():
    import inspect
    from gui_modules.project import export_actions
    source=inspect.getsource(export_actions._export_selected_resolved_parts)
    assert "export_current_receiving_multibay_dxf" in source
    assert "receiving_bay_preview_request" in source
    from ae_engine import manufacturing_api
    engine_source = inspect.getsource(
        manufacturing_api.resolve_receiving_bay_local_export_geometry
    )
    assert "receiving_bay_assembly_offsets" not in source
    assert "resolve_receiving_bound_bay_export_geometry" in source
    bound_source = inspect.getsource(manufacturing_api.resolve_receiving_bound_bay_export_geometry)
    assert "resolve_receiving_bay_local_export_geometry" in bound_source
    assert "receiving_bay_assembly_offsets" in engine_source
    manufacturing_source = inspect.getsource(
        manufacturing_api.save_selected_resolved_manufacturing_dxf
    )
    assert "save_selected_resolved_manufacturing_dxf" in source
    assert "save_verified_receiving_csv_selected_sheets" not in source
    assert "save_verified_receiving_csv_selected_sheets" in manufacturing_source


@pytest.mark.parametrize("source_kind", ["current-csv", "primary-two-bay"])
@pytest.mark.parametrize("overwrite", [False, True])
def test_public_multibay_nfb_guard_rolls_back_after_first_real_publication(
    tmp_path, monkeypatch, overwrite, source_kind,
):
    """A live Bay witness must survive the final physical DXF transaction."""
    import os
    from hashlib import sha256
    from ae_engine import manufacturing_api as api
    from tests.test_issue3414_scoped_marking_proto import _real_source

    source = _real_source() if source_kind == "primary-two-bay" else _multi()
    root = tmp_path / "output"
    root.mkdir()
    resolve, _ = _provider(source)
    scenes = {(0, bi): resolve(0, bi) for bi in range(2)}
    provider = lambda si, bi: scenes[si, bi]
    flags = ({"base_plate": True} if source_kind == "primary-two-bay"
             else _flags(box_body=False, head=False, door=True, base_plate=True))
    # First prove the same exact source can produce real physical NFB sheets.
    initial = api.export_current_receiving_multibay_dxf(
        source, physical_bay_geometry_provider=provider,
        flags=flags, output_dir=root,
    )
    names = {Path(path).name for path in initial.values()}
    assert len(names) == len(initial) and len(names) > 1
    if source_kind == "primary-two-bay":
        assert len(names) == 2
    else:
        assert sum("inner_door" in name and "panel" in name for name in names) == 2
    assert sum("base_plate" in name and "fixing_plate" not in name for name in names) == 2
    for name in names:
        path = root / name
        doc = ezdxf.readfile(path)
        assert doc.units == 4 and not doc.audit().errors
        if source_kind == "primary-two-bay":
            assert sum(e.dxf.layer == "CUTTING" for e in doc.modelspace()) == 13
            assert sum(e.dxf.layer == "BEND" for e in doc.modelspace()) == 2
        # A distinct old timestamp makes an accidental rewrite observable.
        os.utime(path, ns=(1_600_000_000_000_000_000, 1_600_000_000_000_000_000))
    if not overwrite:
        # Retain the genuinely manufactured control files outside the fresh batch.
        root = tmp_path / "fresh-output"

    def files_witness():
        return {p.name: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                for p in root.iterdir()} if root.exists() else {}

    before = files_witness()
    original = deepcopy(source)
    published = []
    real_replace = os.replace

    def guard():
        if source != original:
            raise ValueError("NFB_LIVE_WORLD_X_CHANGED")

    def replace_after_first_publication(src, dst, *args, **kwargs):
        real_replace(src, dst, *args, **kwargs)
        if (Path(src).parent.name.startswith(".whd-multibay-csv-")
                and Path(dst).parent == root):
            # Observe a genuinely published, readable DXF before changing X.
            doc = ezdxf.readfile(dst)
            assert doc.units == 4 and not doc.audit().errors
            published.append(Path(dst).name)
            if len(published) == 1:
                source["receiving_layout"]["sets"][0]["bays"][1][
                    "nfb_config"]["holes"][0]["manual_x_mm"] += 1.

    monkeypatch.setattr(os, "replace", replace_after_first_publication)
    with pytest.raises(ValueError, match="NFB_LIVE_WORLD_X_CHANGED"):
        api.export_current_receiving_multibay_dxf(
            source, physical_bay_geometry_provider=provider,
            flags=flags, output_dir=root, overwrite=overwrite,
            pre_commit_guard=guard,
        )
    assert published and set(published) <= names
    assert "bay_1__" in published[0]
    assert files_witness() == before
    if source_kind == "primary-two-bay":
        # The changed X must be an effective manufacturing input, not a
        # cosmetic flag: freshly resolve both Bays through the same provider
        # and compare against the real retained baseline files.
        changed_provider, _ = _provider(source)
        for bi in (0, 1):
            old_path = next(Path(path) for path in initial.values()
                            if f"bay_{bi + 1}__base_plate.dxf" in path)
            current = next(part.render_data for part in changed_provider(0, bi).parts
                           if part.part_key == "base_plate")
            receipt = api.verify_saved_part_render_data_dxf(current, old_path)
            assert receipt.ok is (bi == 0)
            print(f"changed source Bay {bi + 1}: old DXF receipt={receipt.ok}, "
                  f"issues={[issue.category for issue in receipt.issues]}")
    print(f"{source_kind} overwrite={overwrite}: actual published={published}, "
          f"before={before}, after={files_witness()}")
