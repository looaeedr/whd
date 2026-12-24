# -*- coding: utf-8 -*-
"""#3317: the authored Tail lower station must not affect other EndCaps."""
import pytest
from ae_engine import ae
from ae_engine import manufacturing_api as api
from ae_engine.contracts import EndCapPartSpec
from ae_engine.manufacturing_render_data import material_polygon_from_final_scene


def _part(*, model="金庫型", is_tail=True, bottom=None):
    return EndCapPartSpec(
        width=620., depth=185., height=600., thickness=2.,
        frame_width=25., model_name=model, is_tail=is_tail,
        fold_left=15., fold_right=15., fold_top=16., fold_bottom=bottom,
    )


def _call(spec, monkeypatch):
    real = ae._build_stretched_end_cap_scene
    seen = []
    def record(*args, **kwargs):
        seen.append(kwargs)
        return real(*args, **kwargs)
    with monkeypatch.context() as mp:
        mp.setattr(ae, "_build_stretched_end_cap_scene", record)
        scene = api.build_part_scene(spec)
    return material_polygon_from_final_scene(scene), seen


@pytest.mark.parametrize("model,is_tail,bottom,should_override", [
    ("金庫型", True, None, False),
    ("金庫型", True, 48., True),
    ("金庫型", False, 48., False),
    ("受電箱", True, 48., False),
    ("受電箱", False, 48., False),
])
def test_only_authored_vault_tail_lower_fold_is_forwarded(
    monkeypatch, model, is_tail, bottom, should_override,
):
    material, seen = _call(_part(model=model, is_tail=is_tail, bottom=bottom), monkeypatch)
    assert not material.is_empty
    # Receiving uses its independent EndCap builder; it must not be forced
    # through Vault's stretched baseline just to satisfy this regression.
    if model == "受電箱":
        assert seen == []
        return
    assert len(seen) == 1
    forwarded = {k: v for k, v in seen[0].items() if k.startswith("target_fold_")}
    if should_override:
        assert forwarded == {"target_fold_bottom": pytest.approx(bottom)}
    else:
        assert forwarded == {}


def test_authored_tail_lower_fold_ignores_mutable_startup_default(monkeypatch):
    snapshots = []
    for default in (15., 48.):
        with monkeypatch.context() as mp:
            mp.setattr(ae, "ybottom1_def", default)
            material, _ = _call(_part(bottom=48.), mp)
            snapshots.append(material)
    assert snapshots[0].symmetric_difference(snapshots[1]).area < 1e-7


@pytest.mark.parametrize("width,depth,thickness,left,right,bottom,fw", [
    (545., 180.5, 1.5, 14., 16., 48., 25.),
    (710., 240., 3., 18., 19., 50., 32.),
])
def test_authored_vault_tail_x_fold_uses_same_factory_cutting_and_bends(
    width, depth, thickness, left, right, bottom, fw,
):
    from ae_engine.contracts import FoldProfileSegment
    from ae_engine.v_miter_factory_mother_check import _factory_original_shape
    from ae_engine.sheetmetal_drawing import PolylinePrimitive
    from shapely.geometry import Polygon
    spec = EndCapPartSpec(
        width=width, depth=depth, height=600., thickness=thickness,
        frame_width=fw, model_name="\u91d1\u5eab\u578b", is_tail=True,
        fold_left=15., fold_right=15., fold_top=16., fold_bottom=bottom,
        fold_profile_x=(
            FoldProfileSegment(left,-90.,phase6_key="yl1"),
            FoldProfileSegment(width-4*thickness,-90.,core="W-2T",phase6_key="endcap_w_core"),
            FoldProfileSegment(right,None,phase6_key="yr1"),
        ),
    )
    raw=api.build_operator_part_render_data(spec)
    source,_,_,_=_factory_original_shape(spec)
    contour,=tuple(p for p in raw.scene.primitives if isinstance(p,PolylinePrimitive)
                   and p.layer=="CUTTING" and p.semantic_id=="OUTER_BOUNDARY")
    assert Polygon([(q.x,q.y) for q in contour.points]).symmetric_difference(source).area < 1e-7
    assert raw.material.bounds[2]==pytest.approx(width-4*thickness+left+right)
    v=api.project_operator_tail_lower_v_2d_render(spec,raw,choice="v90")
    assert v.fold_guides==raw.fold_guides
    assert v.metadata["tail_lower_v_2d_only"] is True
    with pytest.raises(ValueError):api.reject_tail_lower_v_preview_for_dxf(v)


def test_authored_unchanged_side_folds_preserve_exact_baseline_primitives():
    # A real baseline file can encode the right 15 mm fold as
    # 14.999999999999886; the explicit decimal is not a material change.
    legacy=ae._build_stretched_end_cap_scene(
        "\u91d1\u5eab\u578b",400.,600.,250.,2.,25.,is_tail=True,target_fold_bottom=48.,
    )
    authored=ae._build_stretched_end_cap_scene(
        "\u91d1\u5eab\u578b",400.,600.,250.,2.,25.,is_tail=True,target_fold_bottom=48.,
        target_fold_left=15.,target_fold_right=15.,
    )
    assert authored.params==legacy.params
    assert authored.scene.primitives==legacy.scene.primitives
    changed=ae._build_stretched_end_cap_scene(
        "\u91d1\u5eab\u578b",400.,600.,250.,2.,25.,is_tail=True,target_fold_bottom=48.,
        target_fold_left=14.,target_fold_right=16.,
    )
    assert changed.params["yl1"]==14. and changed.params["yr1"]==16.
    assert changed.scene.primitives!=legacy.scene.primitives
