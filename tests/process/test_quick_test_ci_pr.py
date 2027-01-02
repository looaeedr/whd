"""Mandatory GitHub PR fast feedback must execute real, exact-head selectors."""
import json
import subprocess

import pytest

from tools import quick_test


BASE = "a" * 40
HEAD = "b" * 40


def _fake_pr(monkeypatch, tmp_path, changed, *, body="", base_ref="localX",
             checkout_head=HEAD, head=HEAD):
    event = {
        "pull_request": {
            "base": {"ref": base_ref, "sha": BASE},
            "head": {"sha": head},
            "body": body,
        }
    }
    source = tmp_path / "event.json"
    source.write_text(json.dumps(event), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(source))

    def fake_git(argv, *, capture_output, check):
        assert argv[:3] == ["git", "-C", str(tmp_path)]
        if argv[3:] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(argv, 0, (checkout_head + "\n").encode(), b"")
        if argv[3:8] == ["diff", "--no-ext-diff", "--name-only", "-z", BASE]:
            assert argv[8] == HEAD
            return subprocess.CompletedProcess(
                argv, 0, b"\x00".join(s.encode() for s in changed) + b"\x00", b""
            )
        raise AssertionError(f"unexpected Git command: {argv}")

    monkeypatch.setattr(quick_test.subprocess, "run", fake_git)
    return lambda: quick_test._ci_pr_inputs(tmp_path)


def test_ci_pr_requires_real_test_for_product_change(monkeypatch, tmp_path):
    select = _fake_pr(monkeypatch, tmp_path, ("gui_modules/application/custom_part_controls.py",))
    with pytest.raises(ValueError, match="CI_PR_FAST_FEEDBACK_REQUIRED"):
        select()


def test_ci_pr_selects_changed_regression_and_existing_compat(monkeypatch, tmp_path):
    select = _fake_pr(
        monkeypatch, tmp_path,
        ("gui_modules/application/custom_part_controls.py",
         "tests/test_issue1462_custom_parts.py"),
        body="Fast-Feedback-Tests: tests/test_phase6_fold_designer.py::test_legacy",
    )
    changed, requested, required = select()
    assert required is True
    assert "tests/test_issue1462_custom_parts.py" in changed
    assert requested == ("tests/test_phase6_fold_designer.py::test_legacy",)


def test_ci_pr_can_use_existing_test_without_editing_test_file(monkeypatch, tmp_path):
    select = _fake_pr(monkeypatch, tmp_path, ("fold_designer_bridge.py",),
                      body="Fast-Feedback-Tests: tests/test_issue1462_custom_parts.py")
    _, requested, required = select()
    assert required is True
    assert requested == ("tests/test_issue1462_custom_parts.py",)


def test_ci_pr_rejects_only_governance_tests_for_product_change(monkeypatch, tmp_path):
    select = _fake_pr(
        monkeypatch, tmp_path, ("gui.py", "tests/process/test_change_test_profile.py"),
        body="Fast-Feedback-Tests: tests/process/test_change_test_profile.py",
    )
    with pytest.raises(ValueError, match="CI_PR_FAST_FEEDBACK_REQUIRED"):
        select()


def test_ci_pr_governance_only_is_not_product_change(monkeypatch, tmp_path):
    select = _fake_pr(
        monkeypatch, tmp_path,
        (".github/workflows/whd-product-regression.yml",
         "tools/quick_test.py", "tests/process/test_quick_test_ci_pr.py"),
    )
    _, requested, required = select()
    assert not required
    assert not requested


@pytest.mark.parametrize("kwargs,error", [
    ({"base_ref": "cleanup/2d-3d-sync"}, "CI_PR_BASE_MUST_BE_LOCALX"),
    ({"checkout_head": "c" * 40}, "CI_PR_EXACT_HEAD_MISMATCH"),
    ({"head": "not-a-sha"}, "CI_PR_SHA_INVALID"),
    ({"body": "Fast-Feedback-Tests: tests/test_a.py\nFast-Feedback-Tests: tests/test_b.py"},
     "CI_PR_DUPLICATE_FEEDBACK_MARKER"),
])
def test_ci_pr_rejects_invalid_or_ambiguous_evidence(monkeypatch, tmp_path, kwargs, error):
    select = _fake_pr(monkeypatch, tmp_path, ("gui.py",), **kwargs)
    with pytest.raises(ValueError, match=error):
        select()


def test_ci_pr_rejects_empty_diff(monkeypatch, tmp_path):
    select = _fake_pr(monkeypatch, tmp_path, ())
    with pytest.raises(ValueError, match="CI_PR_EMPTY_DIFF"):
        select()


def test_ci_dry_run_is_never_counted_as_executed(monkeypatch, tmp_path, capsys):
    output = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(
        quick_test, "_ci_pr_inputs",
        lambda root: (("gui.py", "tests/test_issue1462_custom_parts.py"), (), True),
    )
    assert quick_test.main(["--ci-pr", "--dry-run"]) == 0
    plan = dict(row.split("=",1) for row in output.read_text(encoding="utf-8").splitlines())
    count, digest = quick_test._ci_focus_plan(("tests/test_issue1462_custom_parts.py",))
    assert plan == {"run":"true", "focus_count":str(count),
                    "focus_sha256":digest, "focus_lanes":"[0]"}
    assert "WHD_QUICK_TEST_NOT_EXECUTED=true" in capsys.readouterr().out


def test_ci_pr_disallows_overriding_diff_with_untrusted_selector(monkeypatch):
    assert quick_test.main(["--ci-pr", "--test", "tests/test_issue1462_custom_parts.py"]) == 2


def test_workflow_requires_real_fast_feedback_before_shard_fanout():
    from pathlib import Path
    workflow = (Path(__file__).resolve().parents[2] /
                ".github/workflows/whd-product-regression.yml").read_text("utf-8")
    assert "python tools/quick_test.py --ci-pr --dry-run" in workflow
    assert "xvfb-run -a python tools/quick_test.py --ci-pr" in workflow
    assert workflow.index("Execute focused tests before all product shards") < workflow.index("\n  test-shard:")
    assert "focused-preflight:" in workflow
    assert "needs: prepare" in workflow
    assert "if: needs.prepare.outputs.focus_run == 'true'" in workflow
    assert workflow.count("needs: [prepare, focused-preflight]") == 2
    assert "needs: [prepare, focused-preflight, test-shard, canonical-collection]" in workflow
    assert "needs.focused-preflight.result == 'success'" in workflow
    assert 'test "$FOCUSED_RESULT" = success' in workflow
    assert 'test "$FOCUSED_RESULT" = skipped' in workflow
    assert 'test "$FOCUS_RUN" = false' in workflow
    assert "--focus-lane" in workflow and "--focus-count" in workflow and "--focus-sha256" in workflow


@pytest.mark.parametrize("windows", [False, True])
def test_ci_pr_routes_the_real_native_cadcraft_test_to_windows(
    monkeypatch, tmp_path, capsys, windows,
):
    native = "tests/test_issue1959_native_windows_whd_button_e2e.py"
    portable = "tests/test_issue1462_custom_parts.py"
    (tmp_path / "tests").mkdir()
    for path in (native, portable):
        (tmp_path / path).touch()
    monkeypatch.setattr(quick_test, "_CI_PR_WINDOWS", windows)
    select = _fake_pr(monkeypatch, tmp_path, ("gui.py", native, portable))
    changed, requested, required = select()
    assert required
    assert set(changed) == {"gui.py", portable} | ({native} if windows else set())
    assert not requested
    assert ("WHD_CI_PR_NATIVE_CADCRAFT=DEDICATED_WINDOWS_WORKFLOW" in
            capsys.readouterr().out) == (not windows)


def test_ci_pr_does_not_count_native_test_as_linux_feedback(monkeypatch, tmp_path):
    native = "tests/test_issue1959_native_windows_whd_button_e2e.py"
    monkeypatch.setattr(quick_test, "_CI_PR_WINDOWS", False)
    select = _fake_pr(monkeypatch, tmp_path, ("gui.py", native))
    with pytest.raises(ValueError, match="CI_PR_FAST_FEEDBACK_REQUIRED"):
        select()
    select = _fake_pr(monkeypatch, tmp_path, (native,),
                      body=f"Fast-Feedback-Tests: {native}::test_real")
    with pytest.raises(ValueError, match="CI_PR_WINDOWS_NATIVE_TEST_REQUIRES_DEDICATED_WORKFLOW"):
        select()


def test_native_cadcraft_route_still_triggers_and_executes():
    from pathlib import Path
    workflow = Path(__file__).resolve().parents[2] / ".github/workflows/whd-issue1959-cadcraft-command-draw.yml"
    text = workflow.read_text("utf-8")
    native = "tests/test_issue1959_native_windows_whd_button_e2e.py"
    triggers, windows_job = text.split("\n  windows-native-cadcraft-commands:", 1)
    assert f'- "{native}"' in triggers
    assert "runs-on: windows-" in windows_job
    assert f"python -m pytest -q {native}" in windows_job

def test_focused_matrix_partitions_every_mandatory_selector_exactly_once():
    selectors = tuple(f"tests/test_group_{i}.py" for i in range(11))
    count, digest = quick_test._ci_focus_plan(selectors)
    assert count == 6
    lanes = tuple(quick_test._ci_focus_partition(selectors, i, count, digest)
                  for i in range(count))
    assert all(lanes)
    assert sum(map(len, lanes)) == len(selectors)
    assert set().union(*(set(x) for x in lanes)) == set(selectors)
    for wrong in ((0, count - 1, digest), (count, count, digest),
                  (0, count, "0" * 64)):
        with pytest.raises(ValueError, match="CI_PR_FOCUS"):
            quick_test._ci_focus_partition(selectors, *wrong)


def test_focused_five_file_timeout_case_runs_one_selector_per_lane():
    selectors = (
        "tests/test_issue3509_l_primary_project.py",
        "tests/test_issue3509_left_mixed_strip_main.py",
        "tests/test_issue3509_left_mixed_strip_project.py",
        "tests/test_issue3509_left_shared_opening_strip_main.py",
        "tests/test_issue3509_left_shared_opening_strip_project.py",
    )
    count, digest = quick_test._ci_focus_plan(selectors)
    assert count == 5
    assert tuple(quick_test._ci_focus_partition(selectors, i, count, digest)
                 for i in range(count)) == tuple((p,) for p in selectors)

def test_focus_lane_cli_recomputes_original_selection_and_refuses_wrong_digest(monkeypatch,tmp_path,capsys):
    files=("tests/test_a.py","tests/test_b.py","tests/test_c.py")
    for path in files:
        dest=tmp_path/path;dest.parent.mkdir(exist_ok=True);dest.touch()
    monkeypatch.setattr(quick_test,"ROOT",tmp_path)
    monkeypatch.setattr(quick_test,"_ci_pr_inputs",lambda root:(("gui.py",*files),(),True))
    calls=[]
    def run(argv,**kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv,0)
    monkeypatch.setattr(quick_test.subprocess,"run",run)
    count,digest=quick_test._ci_focus_plan(files)
    args=["--ci-pr","--focus-lane","1","--focus-count",str(count),"--focus-sha256",digest]
    assert quick_test.main(args)==0
    assert calls[-1][-1:]==[files[1]]
    args[-1]="0"*64
    assert quick_test.main(args)==2
    assert len(calls)==1
    assert quick_test.main(["--ci-pr","--focus-lane","0"])==2
    assert quick_test.main(["--test",files[0],"--focus-lane","0","--focus-count",str(count),
                            "--focus-sha256",digest])==2



def test_observed_wide_focused_timeout_keeps_all_whole_selectors():
    """PR 3757 had 29 files, including slow native Main; never drop coverage."""
    selectors = tuple(f"tests/test_group_{i}.py" for i in range(29))
    count, digest = quick_test._ci_focus_plan(selectors)
    assert count == 15
    lanes = tuple(quick_test._ci_focus_partition(selectors, i, count, digest)
                  for i in range(count))
    assert all(1 <= len(lane) <= 2 for lane in lanes)
    assert sorted(x for lane in lanes for x in lane) == sorted(selectors)
    assert sum(map(len, lanes)) == len(selectors)
    # The original six runners remain the concurrency limit; broad exact
    # feedback simply runs additional independent waves without longer jobs.
    from pathlib import Path
    workflow = Path(__file__).resolve().parents[2] / ".github/workflows/whd-product-regression.yml"
    text = workflow.read_text("utf-8")
    block = text.split("  focused-preflight:", 1)[1].split("  canonical-collection:", 1)[0]
    assert "max-parallel: 6" in block and "timeout-minutes: 45" in block
    assert quick_test._ci_focus_plan(tuple(f"tests/test_group_{i}.py" for i in range(60)))[0] == 18
