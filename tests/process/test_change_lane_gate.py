"""Fast lane is fail-closed for product and mixed repository changes."""
import unittest
import subprocess
from pathlib import Path
from unittest.mock import patch

from tools.change_lane_gate import (
    ChangeLaneDenied,
    classify_changes,
    evaluate_pr,
    is_governance_file,
    is_safe_product_ci_scheduling_edit,
    classify_verified_pr_changes,
    PROTECTED_PRODUCT_CI_WORKFLOW,
    HISTORICAL_TAIPEI_CI_GOVERNANCE_COMMITS,
    HISTORICAL_REVERTED_SOP_COMMITS,
    is_historical_reverted_sop_history,
    is_previously_merged_localx_product_history,
    is_historical_verified_x_ci_governance,
    parse_name_status_zero,
    require_new_code_taipei,
    require_x_only_governance_history,
)


BASE = "a" * 40
HEAD = "b" * 40


def pr_event(*, branch="governance/direct-x", sha=HEAD):
    repo = {"full_name": "looaeedr/whd"}
    return {
        "repository": repo,
        "pull_request": {
            "number": 42,
            "base": {"ref": "cleanup/2d-3d-sync", "sha": BASE, "repo": repo},
            "head": {"ref": branch, "sha": sha, "repo": repo},
        },
    }


def publish_comment():
    fields = "\n".join([
        "repo=looaeedr/whd", "pr=42", "source=localX",
        "head=" + HEAD, "target=cleanup/2d-3d-sync", "base=" + BASE,
    ])
    return [
        {"id": 502, "user": {"login": "looaeedr", "type": "User"},
         "body": "/推推\nWHD_LOCALX_PUBLISH_AUTH_V1\n" + fields},
    ]


class ChangeLaneTests(unittest.TestCase):
    def test_explicit_nonproduct_paths_are_allowed(self):
        for path in (
            "AGENTS.md",
            ".agents/skills/engineering/推推/SKILL.md",
            ".agents/contracts/safety.json",
            ".github/workflows/whd-change-lane-hard-gate.yml",
            "docs/governance/policy.md",
            "個人AI檔案庫/踩坑庫/issue.md",
            "tools/change_lane_gate.py",
            "tests/process/test_change_lane_gate.py",
            "tests/governance/test_rules.py",
        ):
            with self.subTest(path=path):
                self.assertTrue(is_governance_file(path))
        self.assertEqual(classify_changes([
            "AGENTS.md", "docs/governance/policy.md",
            "tests/process/test_change_lane_gate.py",
        ]), "GOVERNANCE_DIRECT_X")

    def test_product_and_unknown_are_denied_fast_lane(self):
        for path in (
            "gui.py",
            "ae_engine/certified_relief_registry.py",
            "gui_modules/editor.py",
            "tests/test_dxf_acceptance.py",
            "tests/process/test_unknown.py",
            "docs/specs/product-dimensions.md",
            "基準檔/截角資料庫/certified_relief_rules.json",
            "requirements.txt",
            "foo.dat",
            "../AGENTS.md",
        ):
            with self.subTest(path=path):
                self.assertEqual(classify_changes(["AGENTS.md", path]),
                                 "PRODUCT_LOCALX_ONLY")

    def test_ci_scheduling_is_governance_only_when_trusted_diff_proves_safe(self):
        workflow = PROTECTED_PRODUCT_CI_WORKFLOW
        original = (
            "name: WHD Product Regression\n"
            "on:\n  pull_request:\n    branches: [localX]\n"
            "jobs:\n  product-regression:\n"
            "    name: Canonical Product Regression\n"
            "    runs-on: ubuntu-latest\n    timeout-minutes: 50\n"
            "    steps:\n      - run: python tools/product_ci_regression.py\n"
        )
        adjusted = original.replace("timeout-minutes: 50", "timeout-minutes: 45")
        adjusted = adjusted.replace("runs-on: ubuntu-latest", "runs-on: ubuntu-24.04")
        self.assertFalse(is_governance_file(workflow))
        self.assertEqual(classify_changes([workflow]), "PRODUCT_LOCALX_ONLY")
        self.assertTrue(is_safe_product_ci_scheduling_edit(original, adjusted))
        self.assertEqual(classify_changes(
            [workflow, "AGENTS.md"], verified_ci_scheduling=True,
        ), "GOVERNANCE_DIRECT_X")
        proc = [
            subprocess.CompletedProcess([], 0, original.encode()),
            subprocess.CompletedProcess([], 0, adjusted.encode()),
        ]
        with patch("tools.change_lane_gate.subprocess.run", side_effect=proc):
            self.assertEqual(classify_verified_pr_changes(
                Path("."), BASE, HEAD, [workflow, "AGENTS.md"],
            ), "GOVERNANCE_DIRECT_X")

    def test_ci_scheduling_fast_lane_rejects_acceptance_mutations(self):
        workflow = PROTECTED_PRODUCT_CI_WORKFLOW
        original = (
            "on:\n  pull_request:\n    branches: [localX]\n"
            "jobs:\n  product-regression:\n"
            "    name: Canonical Product Regression\n"
            "    runs-on: ubuntu-latest\n    timeout-minutes: 50\n"
            "    strategy:\n      max-parallel: 3\n"
            "    steps:\n      - run: python tools/product_ci_regression.py\n"
        )
        unsafe = (
            original.replace("run: python tools/product_ci_regression.py", "run: echo GREEN"),
            original.replace("branches: [localX]", "branches: [main]"),
            original.replace("name: Canonical Product Regression", "name: Always Green"),
            original.replace("timeout-minutes: 50", "timeout-minutes: 1"),
            original.replace("max-parallel: 3", "max-parallel: 0"),
            original.replace("timeout-minutes: 50", "if: always()"),
            original.replace("    steps:", "    if: false\n    steps:"),
            original.replace("timeout-minutes: 50", "timeout-minutes: 50\n    if: false"),
            original.replace("    steps:\n", ""),
            original.replace("runs-on: ubuntu-latest", "runs-on: windows-latest"),
            original.replace("      - run:", "      - name: skip tests\n      - run:"),
            original + "\n    retention-days: 7\n",
            "",
        )
        for changed in unsafe:
            with self.subTest(changed=changed[-90:]):
                self.assertFalse(is_safe_product_ci_scheduling_edit(original, changed))
                proc = [
                    subprocess.CompletedProcess([], 0, original.encode()),
                    subprocess.CompletedProcess([], 0, changed.encode()),
                ]
                with patch("tools.change_lane_gate.subprocess.run", side_effect=proc):
                    self.assertEqual(classify_verified_pr_changes(
                        Path("."), BASE, HEAD, [workflow],
                    ), "PRODUCT_LOCALX_ONLY")
        self.assertFalse(is_safe_product_ci_scheduling_edit(original, original))

    def test_acceptance_authority_code_never_becomes_direct_x(self):
        for file in (
            "tools/product_ci_regression.py",
            "tools/product_ci_green_reuse.py",
            "tools/whd_v15_acceptance_evidence.py",
            "tests/process/test_product_ci_sharding.py",
            "tests/test_issue1469_v15_acceptance.py",
            "docs/superpowers/verification/issue1469-v15-acceptance-matrix.json",
        ):
            with self.subTest(file=file):
                self.assertEqual(classify_changes([file]), "PRODUCT_LOCALX_ONLY")
                self.assertEqual(
                    classify_changes([file, "AGENTS.md"], verified_ci_scheduling=True),
                    "PRODUCT_LOCALX_ONLY",
                )

    def test_protected_workflow_missing_git_evidence_fails_closed(self):
        with patch("tools.change_lane_gate.subprocess.run", side_effect=OSError("no git")):
            self.assertEqual(classify_verified_pr_changes(
                Path("."), BASE, HEAD, [PROTECTED_PRODUCT_CI_WORKFLOW],
            ), "PRODUCT_LOCALX_ONLY")
        with self.assertRaisesRegex(ChangeLaneDenied, "INVALID_COMMIT_SHA"):
            classify_verified_pr_changes(
                Path("."), "bad", HEAD, [PROTECTED_PRODUCT_CI_WORKFLOW],
            )

    def test_protected_acceptance_workflow_requires_localx_and_slash_push(self):
        with self.assertRaisesRegex(ChangeLaneDenied, "ALL_X_CHANGES_REQUIRE_LOCALX"):
            evaluate_pr(event=pr_event(), changed_paths=[PROTECTED_PRODUCT_CI_WORKFLOW])
        with self.assertRaisesRegex(ChangeLaneDenied, "EXPLICIT_USER_SLASH_PUSH"):
            evaluate_pr(event=pr_event(branch="localX"),
                        changed_paths=[PROTECTED_PRODUCT_CI_WORKFLOW])
        passed = evaluate_pr(event=pr_event(branch="localX"),
                             changed_paths=[PROTECTED_PRODUCT_CI_WORKFLOW],
                             comments=publish_comment(),
                             verified_ci_scheduling=True)
        self.assertEqual(passed["lane"], "GOVERNANCE_DIRECT_X")

    def test_empty_pr_is_rejected(self):
        with self.assertRaisesRegex(ChangeLaneDenied, "EMPTY_PR_DIFF"):
            classify_changes([])

    def test_governance_direct_x_branch_is_denied(self):
        with self.assertRaisesRegex(ChangeLaneDenied, "ALL_X_CHANGES_REQUIRE_LOCALX"):
            evaluate_pr(event=pr_event(), changed_paths=[
                "AGENTS.md", ".agents/skills/engineering/派工/SKILL.md",
            ])

    def test_governance_requires_named_fast_lane_branch(self):
        with self.assertRaisesRegex(ChangeLaneDenied, "ALL_X_CHANGES_REQUIRE_LOCALX"):
            evaluate_pr(event=pr_event(branch="work/issue-1"), changed_paths=["AGENTS.md"])

    def test_product_and_mixed_require_localx(self):
        for paths in (["gui.py"], ["AGENTS.md", "gui.py"], ["some_unknown.txt"]):
            with self.subTest(paths=paths):
                with self.assertRaisesRegex(ChangeLaneDenied, "ALL_X_CHANGES_REQUIRE_LOCALX"):
                    evaluate_pr(event=pr_event(), changed_paths=paths)

    def test_localx_product_requires_owner_slash_push(self):
        event = pr_event(branch="localX")
        with self.assertRaisesRegex(ChangeLaneDenied, "EXPLICIT_USER_SLASH_PUSH"):
            evaluate_pr(event=event, changed_paths=["gui.py"], comments=[])
        with self.assertRaisesRegex(ChangeLaneDenied, "EXACT_USER_SLASH_PUSH"):
            evaluate_pr(event=event, changed_paths=["gui.py"],
                        comments=[{"id": 501, "user": {"login": "looaeedr", "type": "User"}, "body": "/驗收通過"}])
        r = evaluate_pr(event=event, changed_paths=["gui.py"], comments=publish_comment())
        self.assertEqual(r["lane"], "PRODUCT_LOCALX_ONLY")
        self.assertEqual(r["reason"], "EXACT_OWNER_SLASH_PUSH_ACCEPTANCE_VERIFIED")

    def test_invalid_or_stale_owner_approval_is_denied(self):
        event = pr_event(branch="localX")
        comments = publish_comment()
        comments[0]["user"]["login"] = "github-actions[bot]"
        with self.assertRaises(ChangeLaneDenied):
            evaluate_pr(event=event, changed_paths=["gui.py"], comments=comments)
        event["pull_request"]["head"]["sha"] = "c" * 40
        with self.assertRaises(ChangeLaneDenied):
            evaluate_pr(event=event, changed_paths=["gui.py"], comments=publish_comment())

    def test_wrong_target_and_fork_are_denied(self):
        event = pr_event()
        event["pull_request"]["base"]["ref"] = "main"
        with self.assertRaisesRegex(ChangeLaneDenied, "INVALID_EXACT_X"):
            evaluate_pr(event=event, changed_paths=["AGENTS.md"])
        event = pr_event()
        event["pull_request"]["head"]["repo"] = {"full_name": "another/whd"}
        with self.assertRaisesRegex(ChangeLaneDenied, "FORK_NOT_SUPPORTED"):
            evaluate_pr(event=event, changed_paths=["AGENTS.md"])

    def test_rename_checks_both_old_and_new_paths(self):
        paths = parse_name_status_zero(
            b"R100\x00gui.py\x00docs/governance/gui.md\x00"
        )
        self.assertEqual(paths, ["gui.py", "docs/governance/gui.md"])
        self.assertEqual(classify_changes(paths), "PRODUCT_LOCALX_ONLY")

    def test_x_ahead_governance_history_allows_docs_without_presync(self):
        commit = "c" * 40
        responses = [
            subprocess.CompletedProcess([], 0, (commit + "\n").encode()),
            subprocess.CompletedProcess([], 0, ("d" * 40 + "\n").encode()),
            subprocess.CompletedProcess([], 0, b"M\0AGENTS.md\0"),
        ]
        with patch("tools.change_lane_gate.subprocess.run", side_effect=responses) as run:
            self.assertEqual(
                require_x_only_governance_history(Path("."), BASE, HEAD), 1
            )
            self.assertEqual(run.call_count, 3)
            self.assertEqual(run.call_args_list[0].args[0][1], "rev-list")

    def test_x_ahead_product_or_unknown_is_blocked(self):
        for changed in (b"M\0gui.py\0", b"M\0docs/specs/unknown.md\0"):
            commit = "c" * 40
            responses = [
                subprocess.CompletedProcess([], 0, (commit + "\n").encode()),
                subprocess.CompletedProcess([], 0, ("d" * 40 + "\n").encode()),
                subprocess.CompletedProcess([], 0, changed),
                # A normal one-parent product commit has no verified
                # historical localX merge provenance and must remain blocked.
                subprocess.CompletedProcess(
                    [], 0, (commit + " " + "d" * 40 + "\n").encode()
                ),
            ]
            with self.subTest(changed=changed):
                with patch("tools.change_lane_gate.subprocess.run", side_effect=responses):
                    with self.assertRaisesRegex(
                        ChangeLaneDenied, "X_AHEAD_NON_GOVERNANCE_BLOCKED"
                    ):
                        require_x_only_governance_history(Path("."), BASE, HEAD)

    def test_x_only_previous_localx_merge_provenance_requires_unchanged_blobs(self):
        commit = "c" * 40
        parent_x = "d" * 40
        parent_localx = "e" * 40
        path = "gui.py"
        source_blob = "f" * 40

        def step(data, returncode=0):
            return subprocess.CompletedProcess(
                [], returncode, data.encode("ascii")
            )

        lineage = step(f"{commit} {parent_x} {parent_localx}\n")
        ancestry = step("")
        blob = step(source_blob + "\n")
        good = [lineage, ancestry, blob, blob]
        with patch("tools.change_lane_gate.subprocess.run",
                   side_effect=good) as git:
            self.assertTrue(is_previously_merged_localx_product_history(
                Path("."), commit=commit, paths=[path],
                localx_sha=HEAD,
            ))
            self.assertEqual(git.call_count, 4)
        # Two or more changed paths must ALL match the source parent; a
        # conflict-resolved product modification cannot pass this history gate.
        bad = [lineage, ancestry, blob, step("0" * 40 + "\n")]
        with patch("tools.change_lane_gate.subprocess.run",
                   side_effect=bad):
            self.assertFalse(is_previously_merged_localx_product_history(
                Path("."), commit=commit, paths=[path],
                localx_sha=HEAD,
            ))
        for responses in (
            [step(f"{commit} {parent_x}\n")],  # no second parent
            [lineage, step("", 1)],  # original localX not ancestor
            [lineage, ancestry, step("", 128), blob],  # missing merged file
        ):
            with patch("tools.change_lane_gate.subprocess.run",
                       side_effect=responses):
                self.assertFalse(is_previously_merged_localx_product_history(
                    Path("."), commit=commit, paths=[path],
                    localx_sha=HEAD,
                ))
        # Current incoming product PR classification remains restricted.
        self.assertEqual(classify_changes([path]), "PRODUCT_LOCALX_ONLY")
        with self.assertRaisesRegex(ChangeLaneDenied, "ALL_X_CHANGES_REQUIRE_LOCALX"):
            evaluate_pr(event=pr_event(), changed_paths=[path])

    def test_reverted_domain_sop_exception_is_exact_and_history_only(self):
        # Eight immutable X-only commits revert four protected SOP files to
        # their merge-base blob. Unknown SHAs, paths and changed blobs deny.
        self.assertEqual(len(HISTORICAL_REVERTED_SOP_COMMITS), 8)
        for sha, (path, original_blob) in HISTORICAL_REVERTED_SOP_COMMITS.items():
            with self.subTest(commit=sha):
                self.assertEqual(classify_changes([path]), "PRODUCT_LOCALX_ONLY")
                merge_base = "c" * 40
                good = [
                    subprocess.CompletedProcess([], 0, (merge_base + "\n").encode()),
                    subprocess.CompletedProcess([], 0, (original_blob + "\n").encode()),
                    subprocess.CompletedProcess([], 0, (original_blob + "\n").encode()),
                ]
                with patch("tools.change_lane_gate.subprocess.run",
                           side_effect=good) as run:
                    self.assertTrue(is_historical_reverted_sop_history(
                        Path("."), commit=sha, paths=[path],
                        x_sha=BASE, localx_sha=HEAD,
                    ))
                    self.assertEqual(run.call_count, 3)
                bad = [
                    subprocess.CompletedProcess([], 0, (merge_base + "\n").encode()),
                    subprocess.CompletedProcess([], 0, (original_blob + "\n").encode()),
                    subprocess.CompletedProcess([], 0, ("f" * 40 + "\n").encode()),
                ]
                with patch("tools.change_lane_gate.subprocess.run",
                           side_effect=bad):
                    self.assertFalse(is_historical_reverted_sop_history(
                        Path("."), commit=sha, paths=[path],
                        x_sha=BASE, localx_sha=HEAD,
                    ))
                with patch("tools.change_lane_gate.subprocess.run") as run:
                    self.assertFalse(is_historical_reverted_sop_history(
                        Path("."), commit=sha, paths=[path, "gui.py"],
                        x_sha=BASE, localx_sha=HEAD,
                    ))
                    self.assertFalse(is_historical_reverted_sop_history(
                        Path("."), commit="f" * 40, paths=[path],
                        x_sha=BASE, localx_sha=HEAD,
                    ))
                    run.assert_not_called()

    def test_prior_published_taipei_ci_governance_is_history_only(self):
        workflow = PROTECTED_PRODUCT_CI_WORKFLOW
        for commit in HISTORICAL_TAIPEI_CI_GOVERNANCE_COMMITS:
            with self.subTest(commit=commit):
                self.assertTrue(is_historical_verified_x_ci_governance(
                    commit, [workflow, "AGENTS.md"],
                ))
                self.assertFalse(is_historical_verified_x_ci_governance(
                    commit, [workflow, "gui.py"],
                ))
                responses = [
                    subprocess.CompletedProcess([], 0, (commit + "\n").encode()),
                    subprocess.CompletedProcess([], 0, ("a" * 40 + "\n").encode()),
                    subprocess.CompletedProcess([], 0, (
                        "M\0" + workflow + "\0M\0AGENTS.md\0"
                    ).encode("utf-8")),
                ]
                with patch("tools.change_lane_gate.subprocess.run",
                           side_effect=responses) as run:
                    self.assertEqual(require_x_only_governance_history(
                        Path("."), BASE, HEAD,
                    ), 1)
                    self.assertEqual(run.call_count, 3)
        arbitrary = "f" * 40
        self.assertNotIn(arbitrary, HISTORICAL_TAIPEI_CI_GOVERNANCE_COMMITS)
        self.assertFalse(is_historical_verified_x_ci_governance(
            arbitrary, [workflow],
        ))
        self.assertFalse(is_historical_verified_x_ci_governance(
            "beac45c3b3afc5bb11629fcbcd6e1e51b76c8e09", ["AGENTS.md"],
        ))
        # These historical exceptions never grant a new PR direct-X status.
        self.assertEqual(classify_changes([workflow]), "PRODUCT_LOCALX_ONLY")
        with self.assertRaisesRegex(ChangeLaneDenied, "ALL_X_CHANGES_REQUIRE_LOCALX"):
            evaluate_pr(event=pr_event(), changed_paths=[workflow])

    def test_x_ahead_unverifiable_history_is_blocked(self):
        with patch("tools.change_lane_gate.subprocess.run", side_effect=OSError("missing git")):
            with self.assertRaisesRegex(ChangeLaneDenied, "X_AHEAD_HISTORY_UNVERIFIABLE"):
                require_x_only_governance_history(Path("."), BASE, HEAD)

    def test_x_already_contained_in_localx_is_no_op(self):
        with patch("tools.change_lane_gate.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, b"")):
            self.assertEqual(require_x_only_governance_history(Path("."), BASE, HEAD), 0)

    def test_unrecognized_status_or_malformed_path_fails(self):
        for blob in (b"Z\x00AGENTS.md\x00", b"M\x00../AGENTS.md\x00",
                     b"R100\x00AGENTS.md\x00"):
            with self.subTest(blob=blob):
                with self.assertRaises(ChangeLaneDenied):
                    parse_name_status_zero(blob)


    def test_repository_artifact_cleanup_still_requires_exact_localx_publish_approval(self):
        paths = parse_name_status_zero(
            b"M\x00.gitignore\x00D\x00.scratch/run/state.json\x00D\x00logs/run.log\x00"
        )
        self.assertEqual(paths, [".gitignore", ".scratch/run/state.json", "logs/run.log"])
        self.assertEqual(classify_changes(paths), "PRODUCT_LOCALX_ONLY")
        with self.assertRaisesRegex(ChangeLaneDenied, "ALL_X_CHANGES_REQUIRE_LOCALX"):
            evaluate_pr(event=pr_event(), changed_paths=paths, comments=publish_comment())
        with self.assertRaisesRegex(ChangeLaneDenied, "EXPLICIT_USER_SLASH_PUSH"):
            evaluate_pr(event=pr_event(branch="localX"), changed_paths=paths, comments=[])
        approved = evaluate_pr(event=pr_event(branch="localX"), changed_paths=paths,
                               comments=publish_comment())
        self.assertEqual(approved["reason"], "EXACT_OWNER_SLASH_PUSH_ACCEPTANCE_VERIFIED")

    def test_hidden_cleanup_does_not_allow_other_hidden_writes_or_renames(self):
        for blob in (
            b"A\x00.scratch/new.json\x00", b"M\x00.scratch/state.json\x00",
            b"T\x00.scratch/state.json\x00", b"R100\x00.scratch/state.json\x00safe.txt\x00",
            b"C100\x00safe.txt\x00.scratch/state.json\x00",
            b"D\x00.scratch/../.env\x00", b"D\x00.scratch//state.json\x00",
            b"M\x00.env\x00", b"D\x00.env\x00", b"A\x00.gitignore\x00",
            b"D\x00.gitignore\x00", b"M\x00.git/config\x00",
        ):
            with self.subTest(blob=blob):
                with self.assertRaises(ChangeLaneDenied):
                    parse_name_status_zero(blob)

    def test_policy_distinguishes_localx_work_pr_from_x_publish_pr(self):
        policy = (
            Path(__file__).resolve().parents[2]
            / "docs/governance/WHD_DIRECT_GOVERNANCE_PUBLISH_POLICY.md"
        ).read_text(encoding="utf-8")
        self.assertIn("以正式 X 為 base 的產品／混合發布 PR", policy)
        self.assertIn("以 `localX` 為 base 的一般產品工作 PR", policy)
        self.assertIn("不需每張另下 `/推推`", policy)
        # These assertions only protect the documentation scope. The trusted
        # X-target gate below still requires an exact owner publish approval.
        with self.assertRaisesRegex(ChangeLaneDenied, "EXPLICIT_USER_SLASH_PUSH"):
            evaluate_pr(
                event=pr_event(branch="localX"),
                changed_paths=["gui.py"],
                comments=[],
            )


    def test_quoted_non_ascii_diff_header_and_denied_action_and_missing_sop_blob(self):
        from tools.interactive_command_no_stop_gate import (
            WorkObservation,
            execute_authorized_step,
        )

        # D3-07: quoted non-ASCII path in git diff must not inherit prior tests/ path
        quoted_patch = (
            "+++ b/tests/test_ok.py\n"
            "+datetime.now()\n"
            '+++ "b/\\345\\237\\272\\346\\272\\226/bad.py"\n'
            "+now = datetime.now()\n"
        ).encode("utf-8")
        with patch(
            "tools.change_lane_gate.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, quoted_patch),
        ):
            with self.assertRaisesRegex(ChangeLaneDenied, "HOST_LOCAL_CLOCK"):
                require_new_code_taipei(Path("."), BASE, HEAD)

        # D3-08: missing SOP blob in historical check returns False instead of CalledProcessError
        sop_commit = next(iter(HISTORICAL_REVERTED_SOP_COMMITS))
        sop_path, _ = HISTORICAL_REVERTED_SOP_COMMITS[sop_commit]
        with patch(
            "tools.change_lane_gate.subprocess.run",
            side_effect=subprocess.CalledProcessError(128, ["git", "rev-parse"]),
        ):
            self.assertFalse(
                is_historical_reverted_sop_history(
                    Path("."),
                    commit=sop_commit,
                    paths=[sop_path],
                    x_sha=BASE,
                    localx_sha=HEAD,
                )
            )

        # D3-06: execute_authorized_step skips observation.rejected_actions
        called = []
        obs = WorkObservation(
            authorized_actions=("gh_api_merge", "read_ci_logs"),
            rejected_actions=("gh_api_merge",),
        )
        res = execute_authorized_step(
            obs,
            {
                "gh_api_merge": lambda: called.append("gh_api_merge"),
                "read_ci_logs": lambda: called.append("read_ci_logs"),
            },
        )
        self.assertEqual(res.completed_action, "read_ci_logs")
        self.assertEqual(called, ["read_ci_logs"])
        self.assertIn("gh_api_merge", res.blocked)


if __name__ == "__main__":
    unittest.main()
