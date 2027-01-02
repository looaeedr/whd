"""Canonical regression sharding must preserve every selector and every case."""
from collections import Counter
import ast
import json
import os
import textwrap
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import pytest

from tools import product_ci_regression as regression
from tools.product_ci_regression import (
    PYTEST_PATHS, _merge_shard_junit, _pytest_command, shard_paths,
)


@pytest.mark.parametrize("count", [1, 2, 3, 4, 7, 10, 18, 20, len(PYTEST_PATHS)])
def test_each_selector_appears_in_exactly_one_shard(count):
    shards = [shard_paths(i, count) for i in range(count)]
    seen = Counter(path for shard in shards for path in shard)
    if count == 18:
        manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
        special = manifest["split_file"]
        expected_cases = {f"{special}::{name}" for name in manifest["split_case_owners"]}
        bom = manifest["bom_split_file"]
        func = manifest["bom_split_function"]
        expected_bom = {
            f"{bom}::{name}"
            for name in (
                "test_physical_sheets_multiply_without_name_or_topology_grouping",
                "test_invalid_multiplicity_fails_before_any_demand",
                "test_duplicate_physical_or_version_identity_fails_closed",
                "test_formal_family_parts_feed_same_physical_demand_boundary",
            )
        }
        expected_bom.update(
            f"{bom}::{func}[{key.rsplit('-', 2)[0].encode('unicode_escape').decode('ascii')}-{key.rsplit('-', 2)[1]}-{key.rsplit('-', 2)[2]}]"
            for key in manifest["bom_split_case_owners"]
        )
        t15 = manifest["t15_split_file"]
        expected_t15 = {f"{t15}::{name}" for name in manifest["t15_source_functions"]}
        assert len(expected_t15) == 22
        assert set(seen) == (
            (set(PYTEST_PATHS) - {special, bom, t15})
            | expected_cases | expected_bom | expected_t15
        )
        assert len(expected_cases) == 20
        assert len(expected_bom) == 11
    else:
        assert set(seen) == set(PYTEST_PATHS)
    assert all(n == 1 for n in seen.values())
    assert all(shards)
    if count not in (3, 10, 18, 20):
        assert shards == [PYTEST_PATHS[i::count] for i in range(count)]
    elif count == 10:
        dedicated = (
            "tests/test_issue517_receiving_live_switch_ui_export_marking.py",
            "tests/test_issue1469_v15_acceptance.py",
            "tests/test_issue1463_receiving_modes.py",
            "tests/test_issue1466_quantity_bom.py",
            "tests/test_phase6_t15_inner_door_panels.py",
        )
        for index, selector in enumerate(dedicated):
            assert shards[index] == (selector,)
        remainder = tuple(p for p in PYTEST_PATHS if p not in dedicated)
        for index in range(5, 10):
            assert shards[index] == remainder[(index - 5)::5]
    elif count == 20:
        dedicated = (
            "tests/test_issue517_receiving_live_switch_ui_export_marking.py",
            "tests/test_issue1469_v15_acceptance.py",
            "tests/test_issue1463_receiving_modes.py",
            "tests/test_issue1466_quantity_bom.py",
            "tests/test_phase6_t15_inner_door_panels.py",
            "tests/test_issue1112_receiving_set_bay_editor.py",
            "tests/test_issue1503_single_gui_real_tier_2d3d.py",
            "tests/test_issue63_regression_red.py",
            "tests/test_issue1465_quantity_ui.py",
            "tests/test_issue1500_receiving_candidate_main_save.py",
        )
        assert len(dedicated) == len(set(dedicated)) == 10
        for index, selector in enumerate(dedicated):
            assert shards[index] == (selector,)
        remainder = tuple(p for p in PYTEST_PATHS if p not in dedicated)
        for index in range(10, 20):
            assert shards[index] == remainder[(index - 10)::10]
    elif count == 18:
        manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
        owners, durations = manifest["file_owners"], manifest["file_seconds"]
        assert len(owners) == len(durations) == 304
        assert manifest["canonical_selector_count"] == (
            len(PYTEST_PATHS) - len(regression._ACCEPTANCE_OWNERS))
        assert manifest["schema"] == "WHD_PRODUCT_CI_FILE_DURATION_ASSIGNMENT_V2"
        assert manifest["source_run_id"] == 40903796624
        assert manifest["observed_split_run_id"] == 40909061327
        assert manifest["threshold_short_seconds"] == 4
        assert manifest["modeled_critical_path_seconds"] == 141  # historical, pre-rebalance
        assert manifest["rebalance_source_run_id"] == 41197479764
        assert manifest["rebalance_original_owners"] == {
            "tests/test_issue1503_single_gui_real_tier_2d3d.py": 9,
            "tests/test_issue74_divider_side_front_penetration.py": 12,
        }
        assert owners["tests/test_issue1503_single_gui_real_tier_2d3d.py"] == 0
        assert owners["tests/test_issue74_divider_side_front_penetration.py"] == 1
        assert manifest["tier_decouple_source_run_id"] == 41198488801
        assert manifest["tier_decouple_previous_owner"] == 1
        assert manifest["tier_decouple_new_owner"] == 0
        load = [0] * count
        for filename, owner in owners.items():
            assert (owner >= 14) == (durations[filename] <= 4)
            load[owner] += durations[filename]
        # Historical per-file isolated timings are not current shard runtime
        # predictions. Preserve their exact arithmetic for audit only.
        assert max(load) == manifest["rebalance_static_old_file_model_max_seconds"] == 175
        assert sorted(set(owners.values())) == list(range(18))
        special = manifest["split_file"]
        assert special in PYTEST_PATHS
        assert len(manifest["split_case_owners"]) == 20
        assert len(manifest["bom_split_case_owners"]) == 7
        assert manifest["bom_split_source_run_id"] == 41195715050
        assert manifest["bom_rebalance_source_run_id"] == 41203677890
        assert manifest["bom_rebalance_target_case"] == "受電箱-FULL-2"
        assert manifest["bom_rebalance_previous_owner"] == 15
        assert manifest["bom_rebalance_new_owner"] == 16
        assert manifest["bom_split_case_owners"]["受電箱-FULL-2"] == 16
        assert manifest["bom_split_case_owners"]["受電箱-BACK_OPENING-1"] == 15
        assert sorted(manifest["bom_split_case_owners"].values()) == [1, 14, 14, 15, 16, 16, 17]
        assert manifest["bom_split_file"] in PYTEST_PATHS
        assert manifest["t15_split_source_run_id"] == 41197885699
        assert manifest["t15_split_file"] in PYTEST_PATHS
        assert len(manifest["t15_source_functions"]) == 22
        tree = ast.parse((Path(__file__).resolve().parents[2] / special).read_text(encoding="utf-8"))
        actual_cases = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)
                        and n.name.startswith("test_")}
        assert actual_cases == set(manifest["split_case_owners"])
        for index, selectors in enumerate(shards):
            for node in selectors:
                if node.startswith(special + "::"):
                    assert manifest["split_case_owners"][node.rsplit("::", 1)[1]] == index
                elif node.startswith(manifest["bom_split_file"] + "::"):
                    suffix = node.split("::", 1)[1]
                    if suffix.startswith(manifest["bom_split_function"] + "["):
                        case = suffix.removeprefix(manifest["bom_split_function"] + "[")[:-1]
                        # Parametrized pytest node IDs escape the Chinese family name.
                        case = case.replace(r"\u53d7\u96fb\u7bb1", "受電箱").replace(
                            r"\u91d1\u5eab\u578b", "金庫型"
                        )
                        assert manifest["bom_split_case_owners"][case] == index
                    else:
                        assert index == 1
                elif node.startswith(manifest["t15_split_file"] + "::"):
                    function = node.rsplit("::", 1)[1]
                    assert function in manifest["t15_source_functions"]
                    assert index == (
                        1 if function == manifest["t15_critical_function"] else 6
                    )
                elif node in regression._ACCEPTANCE_OWNERS:
                    assert regression._ACCEPTANCE_OWNERS[node] == index
                else:
                    assert owners[node.split("::", 1)[0]] == index
    else:
        assert all(len(shard) >= 1 for shard in shards)
        expected = {
            "tests/test_issue517_receiving_live_switch_ui_export_marking.py": 2,
            "tests/test_issue1463_receiving_modes.py": 1,
            "tests/test_issue1469_v15_acceptance.py": 0,
            "tests/test_issue1466_quantity_bom.py": 1,
            "tests/test_phase6_t15_inner_door_panels.py": 0,
        }
        for selector, target in expected.items():
            assert selector in shards[target]
            assert all(selector not in shard for n, shard in enumerate(shards)
                       if n != target)
        for n, selector in enumerate(PYTEST_PATHS):
            if selector not in expected:
                assert selector in shards[n % 3]



def test_issue2517_new_real_acceptance_suites_are_collected_and_run_exactly_once():
    """Every issue2517 source test must actually run under the existing CI."""
    root = Path(__file__).resolve().parents[2]
    issue_files = {
        "tests/" + path.name
        for path in (root / "tests").glob("test_issue2517_*.py")
    }
    expected = issue_files | {"tests/test_issue293_t5_hole_editor_routing.py"}
    assert len(issue_files) >= 297, "a relevant issue2517 test was removed"
    assert set(regression._ISSUE2517_ACCEPTANCE_PATHS) == expected
    assert len(regression._ISSUE2517_ACCEPTANCE_PATHS) == len(expected)
    assert expected.issubset(PYTEST_PATHS)
    assert len(set(PYTEST_PATHS)) == len(PYTEST_PATHS)
    assert set(regression._ISSUE2517_ACCEPTANCE_OWNERS.values()) == set(range(2, 18))
    for filename in expected:
        assert (root / filename).is_file()
    seen = Counter(path for i in range(18) for path in shard_paths(i, 18))
    assert all(seen[filename] == 1 for filename in expected)
    pure_insert = "tests/test_endcap_insert_world_height_native.py"
    assert regression._ADDITIONAL_ACCEPTANCE_OWNERS[pure_insert] == 12
    assert seen[pure_insert] == 1 and pure_insert in shard_paths(12, 18)
    # Preserve immutable, measured October assignments and measured 304 count.
    manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    assert set(manifest["file_owners"]).isdisjoint(expected)
    assert manifest["canonical_file_count"] == 304



def test_measured_rebalance_keeps_all_exact_selectors_unchanged_and_whole():
    # No selector may disappear or execute twice; the two measured heavy
    # files move as complete suites, not individual selected test functions.
    three = [shard_paths(index, 3) for index in range(3)]
    one = shard_paths(0, 1)
    assert len(one) == len(set(one))
    assert Counter(selector for shard in three for selector in shard) == Counter(one)
    assert three[1].count("tests/test_issue1466_quantity_bom.py") == 1
    assert three[0].count("tests/test_phase6_t15_inner_door_panels.py") == 1
    for index in range(3):
        if index != 1:
            assert "tests/test_issue1466_quantity_bom.py" not in three[index]
        if index != 0:
            assert "tests/test_phase6_t15_inner_door_panels.py" not in three[index]
    assert not any(selector.startswith("tests/test_issue1466_quantity_bom.py::")
                   or selector.startswith("tests/test_phase6_t15_inner_door_panels.py::")
                   for selector in one)
    # Product run 52739255573: lane 8 timed out at 99% and lane 9 had
    # only 121s of budget. Relocate two whole measured suites; no split.
    for selector, owner in (
        ("tests/test_issue3509_left_mixed_strip_main.py", 8),
        ("tests/test_issue3509_left_mixed_strip_project.py", 3),
        # Run 52764249321: three original lanes timed out; move complete files.
        ("tests/test_issue3509_right_full_pairs_withdrawal_main.py", 4),
        ("tests/test_issue3508_left_cover_seal_pairs_check.py", 14),
        ("tests/test_issue3509_left_shared_opening_strip_project.py", 10),
        ("tests/test_issue3508_primary_part_dimensions_and_angles.py", 13),
        # Run 52818190962: exact lane 13 timeout at 99%, lane 3 above
        # 1989s. Measured complete suites move to lanes with headroom.
        ("tests/test_issue3508_head_tail_flat_cover_check_main.py", 8),
        ("tests/test_issue3508_manual_hole_editor_source.py", 5),
        ("tests/test_issue3508_opposed_right_seal_composed.py", 15),
        ("tests/test_issue3508_left_fixed_pair_main.py", 5),
        # Run 52859566892 lane 4 timeout at 99%, reallocate two complete suites.
        # Run 52932852178: lane 5 timeout; whole shared-opening Main suite to 1,
        # and the measured rear-left Main suite from 1 to 8.
        ("tests/test_issue3508_rear_left_main.py", 8),
        # Run 53101906568: lane 1/14 exhausted 2100s; observed whole
        # files moved to lanes 9/3 with ~900/1000s measured loads.
        ("tests/test_issue3509_left_shared_opening_strip_main.py", 9),
        ("tests/test_issue3508_left_fixed_pair_check.py", 3),
        # Run 52939578555: lane 8 timeout, lane 2 above 2024s.
        ("tests/test_issue3509_flat_withdraw_main.py", 5),
        ("tests/test_issue3508_wire_pull_part_fold_inputs.py", 15),
        # Run 52873026050: lane 10 timeout; measured headroom on lane 6.
        ("tests/test_issue3508_rear_fixed_pairs_project_persistence.py", 2),
        # Run 52963208512: exact lane 13 at 99% exit 124, move four
        # measured complete files to lanes 2/12 with confirmed headroom.
        ("tests/test_issue3509_three_cover_check_main.py", 12),
        ("tests/test_issue3509_change_direction_main.py", 2),
        ("tests/test_issue3414_receiving_bay_export_identity.py", 2),
        ("tests/test_issue3509_three_cover_main_transaction.py", 12),
        # Run 52980616392: lane 7 timed out at 99%; whole suite to lane 17.
        ("tests/test_issue3508_opposed_side_covers_main.py", 17),
        # Run 53059999891: lane 17 timed out; smaller whole-file moves.
        ("tests/test_issue3508_left_fixed_pair_formal_main.py", 17),
        ("tests/test_issue3508_rear_left_export.py", 4),
        ("tests/test_issue3414_selected_side_frame_marking.py", 4),
        ("tests/test_issue3508_head_tail_fastener_detached_cut.py", 4),
        ("tests/test_issue3508_rear_fixed_pairs_main_gui.py", 1),
        ("tests/test_issue3509_wire_pull_fixed_pairs_main.py", 3),
        ("tests/test_issue3509_mixed_saved_v26_main.py", 9),
        ("tests/test_issue3508_dual_fastener_main_native.py", 4),
        ("tests/test_issue3508_primary_source_workspace.py", 12),
        ("tests/test_issue3508_opposed_right_seal_check.py", 5),
        ("tests/test_issue3508_folded_preview_drift_main.py", 7),
        ("tests/test_issue3509_right_strip_saved_source.py", 7),
        ("tests/test_issue3509_three_cover_selective_main.py", 12),
        ("tests/test_issue3509_three_cover_formal_composed.py", 11),
        ("tests/test_issue3508_dual_fastener_main_routing.py", 5),
        ("tests/test_issue3508_rear_cover_seal_main.py", 2),
    ):
        assert one.count(selector) == 1
        assert [i for i in range(18) if selector in shard_paths(i, 18)] == [owner]


@pytest.mark.parametrize("index,count", [(-1, 3), (3, 3), (0, 0),
                                          (0, len(PYTEST_PATHS) + 1)])
def test_invalid_shard_fails_closed(index, count):
    with pytest.raises(ValueError, match="invalid regression shard"):
        shard_paths(index, count)



def test_eighteen_shard_workflow_keeps_complete_exact_selectors_and_artifact_gate(tmp_path, monkeypatch):
    # The matrix, execution count and receipt merge must agree. If
    # any JUnit artifact is missing, final acceptance must fail closed.
    workflow = (Path(__file__).resolve().parents[2]
                / ".github/workflows/whd-product-regression.yml").read_text(encoding="utf-8")
    # New capacity preserves the existing exact 18-lane selector contract.
    priority = (21, 26, 28, 19, 25, 24, 22, 18, 23, 29, 20, 27, 16, 14,
                0, 6, 10, 8, 13, 3, 11, 5, 9, 15, 17, 12, 2, 4, 7, 1)
    assert sorted(priority) == list(range(30))
    assert set(priority[:12]) == set(range(18, 30))
    assert "shard: [" + ", ".join(map(str, priority)) + "]" in workflow
    assert workflow.count("--shard-count 30") == 2
    # Collection runs alongside the shards without skipping final case proof.
    assert "needs: [prepare, focused-preflight, test-shard, canonical-collection]" in workflow
    assert workflow.count("needs: [prepare, focused-preflight]") == 2
    assert 'test "$FOCUSED_RESULT" = success' in workflow
    assert 'test "$FOCUSED_RESULT" = skipped' in workflow
    assert "name: whd-ci-canonical-collection" in workflow
    assert "--collection-file collection/canonical-collection.txt" in workflow
    assert 'test "$(cat collection/canonical-collection-head.txt)" = ' in workflow
    assert 'test "$COLLECTION_RESULT" = success' in workflow
    assert "for shard in " + " ".join(str(i) for i in range(30)) + "; do" in workflow
    assert "name: whd-ci-shard-" in workflow
    for i in range(30):
        assert f"test -s junit/shard-{i}.xml" in workflow
        assert f"--merge-junit junit/shard-{i}.xml" in workflow

    shards = [shard_paths(i, 18) for i in range(18)]
    assert all(shards)
    manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    split_file = manifest["split_file"]
    bom = manifest["bom_split_file"]
    expected = set(PYTEST_PATHS) - {split_file, bom}
    expected.update(f"{split_file}::{name}" for name in manifest["split_case_owners"])
    expected.update(f"{bom}::{name}" for name in (
        "test_physical_sheets_multiply_without_name_or_topology_grouping",
        "test_invalid_multiplicity_fails_before_any_demand",
        "test_duplicate_physical_or_version_identity_fails_closed",
        "test_formal_family_parts_feed_same_physical_demand_boundary",
    ))
    for key in manifest["bom_split_case_owners"]:
        family, mode, layers = key.rsplit("-", 2)
        escaped = family.encode("unicode_escape").decode("ascii")
        expected.add(f"{bom}::{manifest['bom_split_function']}[{escaped}-{mode}-{layers}]")
    t15 = manifest["t15_split_file"]
    expected.discard(t15)
    expected.update(f"{t15}::{name}" for name in manifest["t15_source_functions"])
    seen = Counter(selector for shard in shards for selector in shard)
    assert set(seen) == expected
    assert all(times == 1 for times in seen.values())
    expanded = [shard_paths(i, 30) for i in range(30)]
    assert all(expanded)
    assert Counter(selector for shard in expanded for selector in shard) == seen
    old_owners = {selector: i for i, shard in enumerate(shards) for selector in shard}
    new_owners = {selector: i for i, shard in enumerate(expanded) for selector in shard}
    moves = {path: (old, 18 + offset)
             for offset, (old, paths) in enumerate(regression._THIRTY_SHARD_DEDICATED_SUITES)
             for path in paths}
    transfers = {path: (old, destination)
                 for old, destination, paths in regression._THIRTY_SHARD_CAPACITY_TRANSFERS
                 for path in paths}
    assert transfers == {
        "tests/test_issue3508_dual_fastener_composed_main_native.py": (11, 25),
        "tests/test_issue3509_l_formal_main.py": (0, 29),
    }
    assert not (set(moves) & set(transfers))
    moves.update(transfers)
    assert len(moves) == 19
    # Repeated lane 8 timeouts and lane 7's measured 2090s require
    # moving these whole-file selectors into their reserved capacity.
    assert moves["tests/test_issue3508_head_fastener_v18_main.py"] == (8, 24)
    assert moves["tests/test_issue3508_folded_preview_drift_main.py"] == (7, 23)
    assert moves["tests/test_issue3509_right_strip_saved_source.py"] == (7, 23)
    assert moves["tests/test_issue3509_three_cover_selective_preview.py"] == (7, 23)
    assert {selector: (owner, new_owners[selector])
            for selector, owner in old_owners.items() if owner != new_owners[selector]} == moves
    assert all(path.endswith(".py") and "::" not in path for path in moves)

    # Run 53190994115: expanded full shards accidentally inherited the
    # generic 900s budget. Exercise the actual runner call, not a duplicate
    # timeout formula. Only the child pytest process is simulated here.
    observed = []
    monkeypatch.setattr(regression, "_tracked_invariants", lambda: {})
    monkeypatch.setattr(regression, "_source_authority_scan", lambda: None)
    monkeypatch.setattr(regression, "_run_bridge_guard", lambda: None)

    def expire(command, *, cwd, timeout):
        observed.append(timeout)
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(regression.subprocess, "call", expire)
    for count in (1, 3, 18, 30):
        assert regression.run(index=0, count=count, junit_out=tmp_path / "report.xml") == 124
    assert observed == [900, 900, 2100, 2100]


def _workflow_phase_script(workflow, name):
    step = workflow.split(f"      - name: {name}\n", 1)[1]
    return textwrap.dedent(step.split("python - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])


def test_draft_localx_defers_only_full_canonical_and_ready_retriggers(tmp_path):
    workflow = (Path(__file__).resolve().parents[2]
                / ".github/workflows/whd-product-regression.yml").read_text(encoding="utf-8")
    assert "types: [opened, synchronize, reopened, ready_for_review, converted_to_draft]" in workflow
    assert "defer_full: ${{ steps.phase.outputs.defer_full }}" in workflow
    assert "if: steps.phase.outputs.defer_full == 'false'" in workflow
    assert workflow.count("needs.prepare.outputs.defer_full == 'false' && needs.prepare.outputs.reuse != 'true'") == 2
    assert workflow.count("needs.focused-preflight.result == 'success'") == 2
    assert workflow.count("needs.focused-preflight.result == 'skipped'") == 2
    assert "if: needs.prepare.outputs.focus_run == 'true'" in workflow
    assert "steps.green-reuse.outputs.reuse != 'true' && github.event.pull_request.base.ref == 'localX'" in workflow
    script = _workflow_phase_script(workflow, "Select development or full exact-head phase")
    for base, draft, expected in (("localX", "true", "true"), ("localX", "false", "false"),
                                  ("cleanup/2d-3d-sync", "true", "false"),
                                  ("cleanup/2d-3d-sync", "false", "false"), ("", "", "false")):
        output = tmp_path / "phase-output"
        output.unlink(missing_ok=True)
        result = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, check=True,
                                env={**os.environ, "PR_BASE": base, "PR_DRAFT": draft,
                                     "GITHUB_OUTPUT": str(output)}, capture_output=True, text=True)
        assert output.read_text(encoding="utf-8") == f"defer_full={expected}\n", result.stdout


def test_draft_or_unknown_phase_never_reports_canonical_green(tmp_path):
    workflow = (Path(__file__).resolve().parents[2]
                / ".github/workflows/whd-product-regression.yml").read_text(encoding="utf-8")
    final = workflow.split("\n  product-regression:\n", 1)[1]
    assert "    if: always()" in final
    assert final.index("Refuse development-only or unknown acceptance phase") < final.index("Fail closed on missing preflight or shard GREEN")
    script = _workflow_phase_script(workflow, "Refuse development-only or unknown acceptance phase")
    for base, draft, defer, allowed in (("localX", "true", "true", False),
                                        ("localX", "true", "false", False),
                                        ("localX", "false", "", False),
                                        ("localX", "false", "true", False),
                                        ("localX", "false", "false", True),
                                        ("cleanup/2d-3d-sync", "true", "false", True)):
        result = subprocess.run([sys.executable, "-c", script], cwd=tmp_path,
                                env={**os.environ, "PR_BASE": base, "PR_DRAFT": draft, "DEFER_FULL": defer},
                                capture_output=True, text=True)
        assert (result.returncode == 0) == allowed, (base, draft, defer, result.stderr)
        if not allowed:
            assert "FULL_CANONICAL_REQUIRED" in result.stderr


def test_final_canonical_verifier_uses_stdlib_and_bounded_named_artifacts():
    workflow = (Path(__file__).resolve().parents[2]
                / ".github/workflows/whd-product-regression.yml").read_text(encoding="utf-8")
    final = workflow.split("\n  product-regression:", 1)[1]
    assert "python -S - <<'PY'" in final
    assert "pip-canonical" not in final
    assert "pip install" not in final
    assert "Verify standard-library-only canonical receipt verifier" in final
    assert 'for shard in ' + ' '.join(str(i) for i in range(30)) + '; do' in final
    assert 'if [ "${#pids[@]}" -eq 4 ]; then' in final
    assert 'if ! wait "$pid"; then failed=true; fi' in final
    assert 'CI_JUNIT_DOWNLOAD_BATCH_FAILED' in final
    assert 'CI_JUNIT_DOWNLOAD_FAILED shard=' in final
    assert 'timeout 120s gh run download "${GITHUB_RUN_ID}"' in final
    assert '--name "whd-ci-shard-${shard}"' in final
    assert '--merge-junit junit/shard-29.xml' in final
    root = Path(__file__).resolve().parents[2]
    subprocess.run(
        [sys.executable, "-S", "-c",
         "import tools.product_ci_regression as regression; "
         "import tools.whd_v15_acceptance_evidence as evidence; "
         "assert callable(regression._merge_shard_junit); "
         "assert callable(evidence.verify)"],
        cwd=root, check=True, timeout=20,
    )


def test_eighteen_shard_final_junit_requires_every_file_and_all_green():
    for count in (18, 30):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [root / f"shard-{i}.xml" for i in range(count)]
            for i, path in enumerate(paths):
                _report(path, [f"case_{i}"])
            output = root / "combined.xml"
            with pytest.raises(ValueError, match="mandatory"):
                _merge_shard_junit(paths[:-1], count, output)
            _merge_shard_junit(paths[::-1], count, output)
            assert len(ET.parse(output).getroot().findall(".//testcase")) == count
            _report(paths[-1], [f"case_{count - 1}"], failing=True)
            with pytest.raises(ValueError, match="non-green"):
                _merge_shard_junit(paths, count, output)



def test_eighteen_shard_gui_split_fails_closed_when_case_missing_or_moved(tmp_path, monkeypatch):
    manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    removed = next(iter(manifest["split_case_owners"]))
    manifest["split_case_owners"].pop(removed)
    path = tmp_path / "missing-gui-case.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(regression, "_EIGHTEEN_SHARD_MANIFEST", path)
    with pytest.raises(ValueError, match="observed GUI cases"):
        shard_paths(0, 18)


def test_eighteen_shard_gui_split_rejects_unapproved_case_owner(tmp_path, monkeypatch):
    manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    first = next(iter(manifest["split_case_owners"]))
    manifest["split_case_owners"][first] = 6
    path = tmp_path / "bad-gui-owner.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(regression, "_EIGHTEEN_SHARD_MANIFEST", path)
    with pytest.raises(ValueError, match="observed GUI cases"):
        shard_paths(0, 18)


def test_bom_split_rejects_missing_parameter_or_unapproved_lane(tmp_path, monkeypatch):
    original = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    name = next(iter(original["bom_split_case_owners"]))
    invalid = json.loads(json.dumps(original))
    invalid["bom_split_case_owners"].pop(name)
    path = tmp_path / "bom-missing.json"
    path.write_text(json.dumps(invalid, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(regression, "_EIGHTEEN_SHARD_MANIFEST", path)
    with pytest.raises(ValueError, match="observed BOM"):
        shard_paths(1, 18)

    invalid["bom_split_case_owners"][name] = 6
    path.write_text(json.dumps(invalid, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="observed BOM"):
        shard_paths(1, 18)


def test_measured_bom_full2_moves_only_one_exact_parameter():
    manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    bom = manifest["bom_split_file"]
    func = manifest["bom_split_function"]
    case = "受電箱-FULL-2".split("-")
    family = case[0].encode("unicode_escape").decode("ascii")
    node = f"{bom}::{func}[{family}-{case[1]}-{case[2]}]"
    shards = [shard_paths(i, 18) for i in range(18)]
    assert node in shards[16]
    assert node not in shards[15]
    assert sum(node in shard for shard in shards) == 1
    assert manifest["bom_split_case_owners"]["受電箱-BACK_OPENING-1"] == 15


def test_bom_split_preserves_every_non18_canonical_file_selector():
    bom = "tests/test_issue1466_quantity_bom.py"
    for count in (1, 3, 10, 20):
        items = [item for i in range(count) for item in shard_paths(i, count)]
        assert items.count(bom) == 1
        assert not any(item.startswith(bom + "::") for item in items)


def test_t15_split_rejects_source_list_drift_or_wrong_owner(tmp_path, monkeypatch):
    manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    critical = manifest["t15_critical_function"]
    assert critical in manifest["t15_source_functions"]
    modified = json.loads(json.dumps(manifest))
    modified["t15_source_functions"].remove(critical)
    path = tmp_path / "t15-missing.json"
    path.write_text(json.dumps(modified, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(regression, "_EIGHTEEN_SHARD_MANIFEST", path)
    with pytest.raises(ValueError, match="T15"):
        shard_paths(1, 18)

    modified = json.loads(json.dumps(manifest))
    modified["t15_critical_owner"] = 6
    path.write_text(json.dumps(modified, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="incomplete or stale"):
        shard_paths(1, 18)


def test_t15_original_file_remains_intact_in_all_non18_schedules():
    t15 = "tests/test_phase6_t15_inner_door_panels.py"
    for count in (1, 3, 10, 20):
        selectors = [p for i in range(count) for p in shard_paths(i, count)]
        assert selectors.count(t15) == 1
        assert not any(p.startswith(t15 + "::") for p in selectors)


def test_duration_manifest_fails_closed_if_a_file_is_missing(tmp_path, monkeypatch):
    manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    assert manifest["file_owners"]
    manifest["file_owners"].pop(next(iter(manifest["file_owners"])))
    path = tmp_path / "stale-duration-manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(regression, "_EIGHTEEN_SHARD_MANIFEST", path)
    with pytest.raises(ValueError, match="incomplete or stale"):
        shard_paths(0, 18)


def test_duration_manifest_rejects_short_file_assigned_to_slow_lane(tmp_path, monkeypatch):
    manifest = json.loads(regression._EIGHTEEN_SHARD_MANIFEST.read_text(encoding="utf-8"))
    short = next(f for f, s in manifest["file_seconds"].items() if s <= 4)
    manifest["file_owners"][short] = 0
    path = tmp_path / "wrong-lane.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(regression, "_EIGHTEEN_SHARD_MANIFEST", path)
    with pytest.raises(ValueError, match="quick-lane authority"):
        shard_paths(0, 18)


def test_gui_performance_and_reentrant_save_contracts_cannot_be_omitted_from_ci():
    # #1792: whole-file selectors prevent the test-selection blind spot
    # uncovered while validating the #1790 Save regression.
    mandatory = {
        "tests/test_phase6_gui_performance_contract.py",
        "tests/test_phase6_part_switch_performance.py",
        "tests/test_issue371_t7_update_runtime_behavior.py",
    }
    assert mandatory.issubset(set(PYTEST_PATHS))
    assert len(PYTEST_PATHS) == len(set(PYTEST_PATHS))
    for path in mandatory:
        assert not any(item.startswith(path + "::") for item in PYTEST_PATHS)


def test_issue1795_sync_envelope_real_tk_suite_is_mandatory():
    # External revision, startup precedence and anti-echo are live Tk
    # acceptance contracts; static source checks cannot replace execution.
    assert "tests/test_phase6_sync_envelope.py" in PYTEST_PATHS


def test_issue1796_main_and_designer_project_roundtrip_is_canonical():
    """Final acceptance must really exercise both global and Designer Save paths."""
    required = {
        "tests/test_phase6_project_file.py::test_global_save_save_as_and_open_round_trip_project_without_forcing_3d",
        "tests/test_phase6_project_file.py::test_main_connected_designer_project_save_as_persists_current_live_canonical_state",
        "tests/test_issue1500_real_nfb_dxf_lifecycle.py",
    }
    assert required.issubset(set(PYTEST_PATHS))
    assert all(PYTEST_PATHS.count(selector) == 1 for selector in required)


def test_outside_bend_bidirectional_gate_cannot_be_omitted_from_product_ci():
    mandatory = {
        "tests/test_outside_bend_bidirectional_hard_gate.py",
        "tests/test_final_scene_input_to_assembly_direction.py::test_physical_3d_input_preview_never_reads_back_from_assembly",
        "tests/test_final_scene_input_to_assembly_direction.py::test_manufacturing_adapter_reads_active_3d_input_not_assembly_result",
    }
    assert mandatory.issubset(set(PYTEST_PATHS))


def _report(path: Path, names, *, failing=False):
    root = ET.Element("testsuites")
    suite = ET.SubElement(root, "testsuite")
    for name in names:
        case = ET.SubElement(suite, "testcase", {
            "classname": "tests.test_dummy",
            "name": name,
        })
        if failing:
            ET.SubElement(case, "failure", {"message": "intentional"})
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def test_merge_retains_all_cases_without_skips_or_dedup():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        a, b, c = [base / f"shard-{i}.xml" for i in range(3)]
        _report(a, ["case_a", "case_b"])
        _report(b, ["case_c"])
        _report(c, ["case_d"])
        output = base / "combined.xml"
        _merge_shard_junit([c, a, b], 3, output)
        cases = ET.parse(output).getroot().findall(".//testcase")
        assert [x.get("name") for x in cases] == [
            "case_a", "case_b", "case_c", "case_d"
        ]


def test_merge_rejects_missing_duplicate_or_non_green_shards():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        a, b, c = [base / f"shard-{i}.xml" for i in range(3)]
        _report(a, ["a"])
        _report(b, ["b"])
        _report(c, ["c"])
        output = base / "combined.xml"
        with pytest.raises(ValueError, match="mandatory"):
            _merge_shard_junit([a, b], 3, output)
        with pytest.raises(ValueError, match="duplicate"):
            _merge_shard_junit([a, a, c], 3, output)
        _report(b, ["b"], failing=True)
        with pytest.raises(ValueError, match="non-green"):
            _merge_shard_junit([a, b, c], 3, output)


def test_pytest_command_uses_only_provided_selectors_and_reports_durations():
    command = _pytest_command(Path("sample.xml"), ("tests/test_issue1464_custom_manufacturing.py",))
    assert "--durations=15" in command
    assert "--junitxml" in command
    assert "tests/test_issue1464_custom_manufacturing.py" in command
    assert "tests/test_issue1465_quantity_ui.py" not in command

# Historical CI plan evidence remains immutable, but must not re-activate
# old preflight instructions or present fixed run metrics as today's status.
@pytest.mark.parametrize("historical_doc", [
    "docs/superpowers/plans/2026-09-15-issue280-permanent-test-reconciliation-and-move.md",
    "docs/superpowers/plans/2026-09-16-issue304-t0-baseline.md",
    "docs/superpowers/plans/2026-09-16-issue305-t1-shard-manifest.md",
    "docs/superpowers/plans/2026-09-16-issue306-t2-non-gui-sharding.md",
    "docs/superpowers/verification/2026-09-16-issue304-t0-baseline.md",
    "docs/superpowers/verification/2026-09-16-issue305-t1-shard-manifest.md",
    "docs/superpowers/verification/2026-09-16-issue306-t2-non-xvfb-sharding.md",
])
def test_closed_ci_history_current_role_has_scope_disclaimer(historical_doc):
    source = (Path(__file__).resolve().parents[2] / historical_doc).read_text(
        encoding="utf-8"
    )
    assert source.startswith("---\nwhd_doc_role: "), historical_doc
    header = source[:1200]
    if "whd_doc_role: CURRENT" in header:
        assert "文件時效界線" in header, historical_doc
        assert "不代表" in header or "不宣稱" in header, historical_doc



def test_retired_execution_ledger_cannot_require_phase6_claim_machine():
    text = (Path(__file__).resolve().parents[2]
            / "個人AI檔案庫/第二層_專案與SOP/06_踩坑記錄與防錯經驗庫.md"
            ).read_text(encoding="utf-8-sig")
    assert "whd_doc_role: REFERENCE" in text[:300]
    assert "**CURRENT 永久防線**：parent/chain continuation" not in text
    assert "**當時的 Master-chain 防線（HISTORICAL／已退役）**" in text
    assert "**當時規格書 Preflight 規則（HISTORICAL／SUPERSEDED）**" in text
    assert "**當時的 stale claim 防線（HISTORICAL／已退役）**" in text
    assert "**當時的 scheduler lease 規則（HISTORICAL／已退役）**" in text
    assert "**當時普通工單（HISTORICAL／SUPERSEDED）**" in text


def test_verify_full_receipt_imports_package_qualified_evidence_module():
    from unittest.mock import patch
    from tools.product_ci_regression import _verify_full_receipt

    with patch("tools.whd_v15_acceptance_evidence.verify", return_value={
        "requirements": {"CPR-01": ["tests/test_a.py::test_x"]},
        "passed_cases": 1,
    }) as mock_verify:
        _verify_full_receipt(Path("dummy.xml"))
        mock_verify.assert_called_once_with(Path("dummy.xml"))


def test_parallel_collection_readback_rejects_missing_or_duplicate_nodes(tmp_path):
    from tools.whd_v15_acceptance_evidence import _load_canonical_collection

    collection = tmp_path / "canonical-collection.txt"
    collection.write_text(
        "tests/test_one.py::test_one\n"
        "tests/test_two.py::test_two[param]\n"
        "2 tests collected\n", encoding="utf-8",
    )
    assert _load_canonical_collection(collection) == {
        "tests/test_one.py::test_one",
        "tests/test_two.py::test_two[param]",
    }
    collection.write_text("0 tests collected\n", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        _load_canonical_collection(collection)
    collection.write_text("tests/test_one.py::test_one\n" * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        _load_canonical_collection(collection)
    collection.unlink()
    with pytest.raises(FileNotFoundError):
        _load_canonical_collection(collection)


def test_parallel_collection_default_keeps_fresh_complete_collection():
    from unittest.mock import patch
    from tools.whd_v15_acceptance_evidence import _load_canonical_collection

    fresh = chr(10).join(("tests/test_one.py::test_one", "tests/test_two.py::test_two[x]", ""))
    with patch("tools.whd_v15_acceptance_evidence.subprocess.check_output",
               return_value=fresh) as mock_collect:
        assert _load_canonical_collection() == {
            "tests/test_one.py::test_one",
            "tests/test_two.py::test_two[x]",
        }
    command = mock_collect.call_args.args[0]
    assert "--collect-only" in command and "-q" in command
    assert "tests/test_issue1469_v15_acceptance.py" in command


def test_parallel_collection_is_passed_into_final_verifier():
    from unittest.mock import patch
    from tools.product_ci_regression import _verify_full_receipt

    with patch("tools.whd_v15_acceptance_evidence.verify", return_value={
        "requirements": {"CPR-01": ["tests/test_one.py::test_one"]},
        "passed_cases": 1,
    }) as mock_verify:
        _verify_full_receipt(Path("dummy.xml"), Path("collection.txt"))
        mock_verify.assert_called_once_with(
            Path("dummy.xml"), collection_path=Path("collection.txt")
        )


def test_release_test_runner_select_batch_isolates_remaining_suffix_after_first_half_passes():
    from tools.phase6_release_test_runner import select_batch

    class _StubJournal:
        def __init__(self, records):
            self._records = records

        def records(self):
            return self._records

    journal = _StubJournal([
        {"status": "failed", "nodeids": ["a", "b", "c", "d"]},
        {"status": "passed", "nodeids": ["a", "b"]},
    ])
    selected = select_batch(["c", "d", "e", "f"], journal, default_batch_size=4)
    assert selected == ["c", "d"]


def test_collected_nodeid_normalizes_windows_path_without_mutating_parameter_escapes():
    from tools.whd_v15_acceptance_evidence import _collected_nodeid

    original = r"tests\test_receiving_nfb_depth_surface_policy.py::test_case[\u58eb\u6797-refs0]"
    expected = r"tests/test_receiving_nfb_depth_surface_policy.py::test_case[\u58eb\u6797-refs0]"
    assert _collected_nodeid(original) == expected
    assert _collected_nodeid("tests/test_example.py::TestClass::test_case") == (
        "tests/test_example.py::TestClass::test_case"
    )
    assert _collected_nodeid("1802 tests collected") is None


def test_issue3414_release_selectors_are_collected_exactly_once():
    required = {
        "tests/test_issue3414_receiving_horizontal_divider_owner.py",
        "tests/test_issue3414_saved_c_copy_source.py",
        "tests/test_issue3414_saved_c_copy_target.py",
        "tests/test_issue3414_saved_c_divider_marking.py",
        "tests/test_issue3414_saved_c_divider_source.py",
        "tests/test_issue3414_upper_panel_owner.py",
        "tests/test_issue3414_upper_panel_marking.py",
        "tests/test_issue3414_upper_panel_copy_source.py",
        "tests/test_issue3414_top_frame_owner.py",
        "tests/test_issue3414_top_frame_marking.py",
        "tests/test_issue3414_upper_side_frame_owner.py",
        "tests/test_issue3414_upper_side_frame_marking.py",
        "tests/test_issue3414_upper_side_frame_copy_source.py",
        "tests/test_issue3414_selected_side_frame_marking.py",
    }
    for count in (1, 3, 10, 18, 20):
        seen = Counter(path for i in range(count) for path in shard_paths(i, count))
        assert all(seen[path] == 1 for path in required)


def test_issue3508_release_selectors_are_collected_exactly_once():
    required = {
        "tests/test_issue3508_front_rear_live_combined.py",
        "tests/test_issue3508_rear_marking_corner.py",
        "tests/test_issue3508_rear_opening.py",
        "tests/test_issue3508_rear_opening_gui.py",
        "tests/test_issue3508_wire_pull_front_face_selection.py",
        "tests/test_issue3508_common_resolved_source.py",
        "tests/test_issue3508_manual_hole_editor_source.py",
        "tests/test_issue3508_primary_fixed_group_batch.py",
        "tests/test_issue3508_primary_source_workspace.py",
        "tests/test_issue3508_wire_pull_physical_face_selection_engine_api.py",
        "tests/test_issue3511_primary_wire_pull_main_export.py",
        "tests/test_issue3508_right_side_opening_main.py",
        "tests/test_issue3508_rear_fixed_pairs_main_gui.py",
        "tests/test_issue3508_head_tail_flat_cover_check.py",
        "tests/test_issue3508_head_tail_flat_cover_check_main.py",
    }
    for count in (1, 3, 10, 18, 20):
        seen = Counter(path for i in range(count) for path in shard_paths(i, count))
        assert all(seen[path] == 1 for path in required)
