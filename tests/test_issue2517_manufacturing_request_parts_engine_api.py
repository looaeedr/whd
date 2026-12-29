# -*- coding: utf-8 -*-
"""#2517 RAW manufacturing request physical-source identity is Engine-only."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from ae_engine import manufacturing_api
from ae_engine import manufacturing_request_parts as source


def test_legacy_vault_and_derived_part_inputs_stay_identical():
    keys = ("box_body", "box_body:left_side", "head", "base_plate:nfb_layer:0", "nfb_pad:1", "door")
    result = manufacturing_api.canonical_manufacturing_request_part_keys(
        {"model": "金庫型"}, keys,
    )
    assert result == ("box_body", "head", "door")
    assert keys == ("box_body", "box_body:left_side", "head", "base_plate:nfb_layer:0", "nfb_pad:1", "door")


def test_enabled_saved_door_grid_replaces_the_logical_request_part_with_engine_cells():
    snapshot = {
        "model": "金庫型", "w": 970.0, "h": 1110.0, "t": 2.0, "fw": 25.0,
        "multi_door_enabled": True,
        "door_layout_columns": [[970.0, [550.0, 560.0]]],
        "door_layout_indicator_states": {
            "0:0": {"mode": "indicator_box", "layers": 1, "groups": [2]},
            "0:1": {"mode": "indicator", "layers": 1, "groups": [3]},
        },
    }
    before = deepcopy(snapshot)
    available = ("box_body", "door", "head")

    result = manufacturing_api.canonical_manufacturing_request_part_keys(
        snapshot, available,
    )

    assert result == ("box_body", "door_c1_r1", "door_c1_r2", "head")
    cells = manufacturing_api.door_layout_cells(
        snapshot["door_layout_columns"], total_width=970.0, total_height=1110.0,
    )
    assert result[1:3] == tuple(manufacturing_api.door_layout_part_key(cell) for cell in cells)
    assert snapshot == before


def test_legacy_missing_indicator_map_keeps_grid_cells_plain_and_disabled_grid_keeps_root_door():
    snapshot = {
        "model": "金庫型", "w": 970.0, "h": 1110.0, "t": 2.0, "fw": 25.0,
        "multi_door_enabled": True,
        "door_layout_columns": [[970.0, [550.0, 560.0]]],
        # A legacy saved project has no indicator map. No ambient GUI state is
        # available to this Engine-only projection.
    }
    keys = manufacturing_api.canonical_manufacturing_request_part_keys(
        snapshot, ("box_body", "door"),
    )
    assert keys == ("box_body", "door_c1_r1", "door_c1_r2")
    cells = manufacturing_api.door_layout_cells(
        snapshot["door_layout_columns"], total_width=970.0, total_height=1110.0,
    )
    planned = manufacturing_api.plan_operator_multi_door_layout_export(
        cells,
        {"w": 970.0, "h": 1110.0, "d": 350.0, "t": 2.0, "fw": 25.0,
         "door_gap_w": 3.5, "door_gap_h": 3.5,
         "door_fold_l": 12.0, "door_fold_r": 12.0,
         "door_fold_t": 12.0, "door_fold_b": 12.0},
        model_name="金庫型", door_layout_features={},
        door_layout_indicator_states=snapshot.get("door_layout_indicator_states", {}),
    )
    assert tuple(name for name, _spec in planned) == (
        "door_c1_r1.dxf", "door_c1_r2.dxf",
    )
    assert all(spec.indicator_hole is None and spec.door_indicator is None
               for _name, spec in planned)

    disabled = {**snapshot, "multi_door_enabled": False}
    assert manufacturing_api.canonical_manufacturing_request_part_keys(
        disabled, ("box_body", "door"),
    ) == ("box_body", "door")


def test_receiving_multi_door_layout_does_not_replace_its_existing_door_inventory():
    snapshot = {
        "model": "受電箱", "multi_door_enabled": True,
        "door_layout_columns": [[970.0, [550.0, 560.0]]],
    }
    assert manufacturing_api.canonical_manufacturing_request_part_keys(
        snapshot, ("box_body", "door"),
    ) == ("box_body", "door")


def test_saved_grid_preserves_explicit_and_unknown_door_ids_and_order():
    snapshot = {
        "model": "金庫型", "w": 970.0, "h": 1110.0, "t": 2.0, "fw": 25.0,
        "multi_door_enabled": True,
        "door_layout_columns": [[970.0, [550.0, 560.0]]],
    }
    canonical = manufacturing_api.canonical_manufacturing_request_part_keys

    assert canonical(snapshot, ("door_c1_r2",)) == ("door_c1_r2",)
    mixed = canonical(snapshot, ("head", "door_c1_r2", "door", "tail"))
    assert mixed == (
        "head", "door_c1_r2", "door_c1_r1", "door_c1_r2", "tail",
    )
    assert canonical(snapshot, ("door_c9_r9",)) == ("door_c9_r9",)
    mixed_unknown = canonical(snapshot, ("door", "door_c9_r9"))
    assert mixed_unknown == ("door_c1_r1", "door_c1_r2", "door_c9_r9")
    with pytest.raises(ValueError, match="stable_id"):
        manufacturing_api.resolve_fold_designer_payload_topology(
            "door_c9_r9", snapshot,
        )

    duplicate_selection = canonical(snapshot, ("door", "door"))
    assert duplicate_selection == (
        "door_c1_r1", "door_c1_r2", "door_c1_r1", "door_c1_r2",
    )

    # The existing immutable Request contract keeps first-seen order while
    # de-duplicating canonical IDs; duplicate physical DTOs remain fail-closed.
    request = manufacturing_api.ManufacturingResolveRequest(
        canonical_part_keys=mixed,
        parts=tuple(
            manufacturing_api.ManufacturingPartInput(part_key=key)
            for key in ("head", "door_c1_r2", "door_c1_r1", "tail")
        ),
    )
    assert request.canonical_part_keys == (
        "head", "door_c1_r2", "door_c1_r1", "tail",
    )
    duplicate_parts = tuple(
        manufacturing_api.ManufacturingPartInput(part_key=key)
        for key in duplicate_selection
    )
    with pytest.raises(ValueError, match="duplicate ManufacturingPartInput.part_key"):
        manufacturing_api.ManufacturingResolveRequest(
            canonical_part_keys=duplicate_selection, parts=duplicate_parts,
        )


def test_actual_committed_receiving_without_manual_workspace_base_adds_source_proven_root():
    from tests.test_receiving_base_physical_3d_z_assembly import _assembled
    snapshot = _assembled()
    before = deepcopy(snapshot)
    keys = manufacturing_api.canonical_manufacturing_request_part_keys(
        snapshot, ("box_body", "head"),
    )
    assert keys == ("box_body", "head", "base_plate")
    assert snapshot == before
    snapshot["nfb_config_submitted"] = False
    assert manufacturing_api.canonical_manufacturing_request_part_keys(
        snapshot, ("box_body", "head"),
    ) == ("box_body", "head")


def test_two_tier_source_replaces_only_legacy_ear_ids_and_keeps_physical_owners(monkeypatch):
    parts = tuple(SimpleNamespace(part_id=f"base_plate:fixing_plate:nfb_layer:{i}:{side}")
                  for i in (0, 1) for side in ("left", "right"))
    calls = []
    def verified(snapshot, *, available_parts):
        calls.append((snapshot, available_parts))
        return parts
    monkeypatch.setattr(source, "receiving_base_fixing_plate_previews", verified)
    snapshot = {"model": "受電箱", "nfb_config_submitted": True,
                "nfb_config": {"layer_count": 2}}
    result = manufacturing_api.canonical_manufacturing_request_part_keys(
        snapshot, ("box_body", "base_plate",
                   "base_plate:fixing_plate:left", "head",
                   "base_plate:nfb_layer:0", "nfb_pad:one"),
    )
    assert result == ("box_body", "base_plate", "head") + tuple(p.part_id for p in parts)
    assert calls == [(snapshot, ("base_plate",))]


def test_unverified_or_stale_two_tier_ear_never_fabricates_parts(monkeypatch):
    def stale(*_args, **_kwargs):
        raise ValueError("EAR_Z_NFB_SOURCE_IDENTITY_DRIFT")
    monkeypatch.setattr(source, "receiving_base_fixing_plate_previews", stale)
    snapshot = {"model": "RECEIVING", "nfb_config_submitted": True,
                "nfb_config": {"layer_count": 2}}
    assert manufacturing_api.canonical_manufacturing_request_part_keys(
        snapshot, ("head", "base_plate:fixing_plate:left"),
    ) == ("head", "base_plate:fixing_plate:left")
    def invalid(*_args, **_kwargs):
        raise ValueError("EAR_PHYSICAL_SOURCE_INVALID")
    monkeypatch.setattr(source, "receiving_base_fixing_plate_previews", invalid)
    with pytest.raises(ValueError, match="EAR_PHYSICAL_SOURCE_INVALID"):
        manufacturing_api.canonical_manufacturing_request_part_keys(snapshot, ("head",))


def test_gui_only_delegates_snapshot_and_workspace_ids(monkeypatch):
    from phase6_manufacturing_adapter import _canonical_part_keys
    seen = []
    def api(snapshot, available_parts):
        seen.append((snapshot, available_parts))
        return ("box_body", "head")
    monkeypatch.setattr(manufacturing_api, "canonical_manufacturing_request_part_keys", api)
    snapshot = {"model": "受電箱"}
    app = SimpleNamespace(_phase6_input_snapshot=snapshot,
                          designer_workspace=SimpleNamespace(available_parts=["box_body", "head"]))
    assert _canonical_part_keys(app) == ("box_body", "head")
    assert seen == [(snapshot, ("box_body", "head"))]


def test_immutable_gui_request_reuses_one_engine_part_inventory_with_live_workspace_edit(
    monkeypatch,
):
    """#2517: the same Request cannot name a different set than its physical DTOs."""
    from phase6_manufacturing_adapter import build_manufacturing_request
    from phase6_manufacturing_contracts import manufacturing_request_fingerprint
    from tests.test_issue356_manufacturing_adapter import _fake_app

    app = _fake_app()
    original_source_parts = tuple(app.designer_workspace.available_parts)
    original = manufacturing_api.canonical_manufacturing_request_part_keys
    selections = []

    def live_engine_selection(snapshot, available_parts):
        selected = original(snapshot, available_parts)
        selections.append((tuple(available_parts), selected))
        if len(selections) == 1:
            # Mimic a synchronously refreshed operator Workspace while other
            # input providers are still materializing the immutable request.
            app.designer_workspace.available_parts = ["box_body", "tail"]
        return selected

    monkeypatch.setattr(
        manufacturing_api, "canonical_manufacturing_request_part_keys",
        live_engine_selection,
    )
    request = build_manufacturing_request(app)
    assert selections == [(original_source_parts, ("box_body", "head"))]
    assert app.designer_workspace.available_parts == ["box_body", "tail"]
    assert request.canonical_part_keys == ("box_body", "head")
    assert tuple(part.part_key for part in request.parts) == request.canonical_part_keys
    assert request.source_fingerprint == manufacturing_request_fingerprint(request)


# #3414 selected Receiving export: request scope and required sources.
_ISSUE3414_EXPORT_SCOPE_PARTS = ("box_body", "head", "tail", "door", "base_plate", "box_body:divider:upper")


def _issue3414_export_scope_snapshot():
    return {
        "model": "受電箱", "active_mode": "set_bay",
        "existing_parts": list(_ISSUE3414_EXPORT_SCOPE_PARTS), "assembly_joint_schema_version": 2,
        "assembly_joints": [], "nfb_config_submitted": False,
    }


def test_unselected_non_nfb_base_is_not_a_request_input():
    source = _issue3414_export_scope_snapshot()
    original = deepcopy(source)
    assert manufacturing_api.canonical_manufacturing_request_part_keys(
        source, _ISSUE3414_EXPORT_SCOPE_PARTS, selected_export_flags={"box_body": True, "base_plate": False}
    ) == tuple(key for key in _ISSUE3414_EXPORT_SCOPE_PARTS if key != "base_plate")
    assert source == original
    # Independently sourced fixing-plate previews do not, on their own,
    # require the root BasePlate render in an unsubmitted Bay.
    with_fixings = _ISSUE3414_EXPORT_SCOPE_PARTS + ("base_plate:fixing_plate:left", "base_plate:fixing_plate:right")
    assert manufacturing_api.canonical_manufacturing_request_part_keys(
        source, with_fixings, selected_export_flags={"box_body": True}
    ) == tuple(key for key in with_fixings if key != "base_plate")


def test_selected_base_submitted_nfb_and_existing_base_joint_remain_dependencies():
    source = _issue3414_export_scope_snapshot()
    for flags in ({"box_body": True, "base_plate": True}, {"base_plate": "true"}):
        assert manufacturing_api.canonical_manufacturing_request_part_keys(source, _ISSUE3414_EXPORT_SCOPE_PARTS, selected_export_flags=flags) == _ISSUE3414_EXPORT_SCOPE_PARTS
    for submitted in (True, "invalid"):
        nfb = {**source, "nfb_config_submitted": submitted}
        assert manufacturing_api.canonical_manufacturing_request_part_keys(nfb, _ISSUE3414_EXPORT_SCOPE_PARTS, selected_export_flags={"box_body": True}) == _ISSUE3414_EXPORT_SCOPE_PARTS
    for subject, target in (("base_plate", "box_body"), ("box_body", "base_plate")):
        joint = {"joint_id": "explicit", "subject_part": subject, "target_part": target,
                 "relation": "INSERT", "source": "USER_ADDED"}
        dependent = {**source, "assembly_joints": [joint]}
        assert manufacturing_api.canonical_manufacturing_request_part_keys(dependent, _ISSUE3414_EXPORT_SCOPE_PARTS, selected_export_flags={"box_body": True}) == _ISSUE3414_EXPORT_SCOPE_PARTS


def test_scope_preserves_invalid_joint_rejection_and_does_not_change_other_families():
    source = _issue3414_export_scope_snapshot()
    bad = {**source, "assembly_joints": [{"joint_id": "bad", "subject_part": "box_body",
             "target_part": "base_plate", "relation": "UNKNOWN", "source": "USER_ADDED"}]}
    with pytest.raises(ValueError):
        manufacturing_api.canonical_manufacturing_request_part_keys(bad, _ISSUE3414_EXPORT_SCOPE_PARTS, selected_export_flags={"box_body": True})
    assert manufacturing_api.canonical_manufacturing_request_part_keys(
        {**source, "model": "金庫型"}, _ISSUE3414_EXPORT_SCOPE_PARTS, selected_export_flags={"box_body": True}
    ) == _ISSUE3414_EXPORT_SCOPE_PARTS
    with pytest.raises((TypeError, ValueError)):
        manufacturing_api.canonical_manufacturing_request_part_keys(source, _ISSUE3414_EXPORT_SCOPE_PARTS, selected_export_flags={"base_plate": "invalid"})


def test_base_child_or_pad_source_keeps_existing_validation_path():
    source = _issue3414_export_scope_snapshot()
    for child in ("base_plate:nfb_layer:0", "base_plate_c1_r1", "nfb_pad:1"):
        result = manufacturing_api.canonical_manufacturing_request_part_keys(
            source, _ISSUE3414_EXPORT_SCOPE_PARTS + (child,), selected_export_flags={"box_body": True},
        )
        assert "base_plate" in result


def test_scoped_request_does_not_render_unselected_base_or_mutate_saved_features():
    from phase6_manufacturing_adapter import (
        SelectedReceivingBayExportSceneSource, build_manufacturing_request,
    )
    from tests.test_issue356_manufacturing_adapter import _fake_app

    app = _fake_app()
    app.designer_workspace.available_parts.append("base_plate")
    app._phase6_input_snapshot["part_features"] = {"base_plate": [{"saved": "untouched"}]}
    original = deepcopy(app._phase6_input_snapshot)
    seen = []

    def render(key, payload):
        seen.append(key)
        if key == "base_plate":
            raise ValueError("INVALID_SELECTED_BASE_SOURCE")
        return None

    request = build_manufacturing_request(
        app, render_data_provider=render,
        scene_payload_builder=SelectedReceivingBayExportSceneSource(
            app._phase6_scene_query_payload_for_part, {"box_body": True, "base_plate": False},
        ),
    )
    assert "base_plate" not in request.canonical_part_keys
    assert "base_plate" not in seen
    assert app._phase6_input_snapshot == original
    with pytest.raises(ValueError, match="INVALID_SELECTED_BASE_SOURCE"):
        build_manufacturing_request(
            app, render_data_provider=render,
            scene_payload_builder=SelectedReceivingBayExportSceneSource(
                app._phase6_scene_query_payload_for_part, {"box_body": True, "base_plate": True},
            ),
        )
    assert app._phase6_input_snapshot == original
