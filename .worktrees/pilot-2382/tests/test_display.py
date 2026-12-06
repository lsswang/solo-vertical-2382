"""Tests for the double-sided flip-board (合展翻转板) exhibition layer."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clay_mold.core import load_json, run_session_plan  # noqa: E402
from clay_mold.display import (  # noqa: E402
    compare_methods,
    derive_assembly_basis,
    run_experiments,
    run_rack_plan,
    set_forms_one_face,
)


class FlipBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pkg = load_json(ROOT / "examples" / "package.json")
        cls.display = load_json(ROOT / "examples" / "display.json")
        cls.base_dir = ROOT / "examples"

    def test_two_short_examples_still_pass(self) -> None:
        # 正常缺口准位 + 只重做局部纹样 两条短例在 worktree 上仍成立。
        normal = run_session_plan(self.pkg, "modular_inset", base_dir=self.base_dir)
        self.assertEqual(normal["chosen_result"]["rework"]["changed_block_ids"], ["BLK-A-PATTERN"])

    def test_assembly_basis_from_chain(self) -> None:
        basis = derive_assembly_basis(self.pkg, self.display, self.base_dir)
        by_id = {s["set_id"]: s for s in basis["assembly_sets"]}
        self.assertTrue(by_id["SET-NORMAL"]["can_form_one_face"])
        self.assertTrue(by_id["SET-A"]["can_form_one_face"])
        self.assertTrue(by_id["SET-NORMAL"]["chain_registered"])
        self.assertEqual(len(by_id["SET-NORMAL"]["edges"]), 2)
        self.assertEqual(len(by_id["SET-A"]["edges"]), 2)
        # Exactly two borrowable frames, one per set.
        self.assertEqual({a["set_id"] for a in basis["allowed_borrow_frames"]}, {"SET-NORMAL", "SET-A"})
        # Same-named drawing never registered into the legal build.
        loc = basis["same_named_locations"][0]
        self.assertEqual(loc["other"]["drawing_id"], "D-TOP-ALT")
        self.assertEqual(loc["other"]["build_id"], "BUILD-TOP-ALT")
        self.assertFalse(loc["other"]["registered_to_legal_build"])

    def test_normal_order_must_install(self) -> None:
        exp = run_experiments(self.pkg, self.display, self.base_dir)
        e1 = exp["experiment_1_normal_must_install"]
        self.assertEqual(e1["status"], "ready")
        self.assertEqual(e1["action"], "install")

    def test_revoke_then_restore_single_borrow(self) -> None:
        exp = run_experiments(self.pkg, self.display, self.base_dir)
        e2 = exp["experiment_2_revoke_then_restore_borrow"]
        self.assertEqual(e2["borrow_overlap_id"], "OV-A-INSERT")
        self.assertFalse(e2["revoked"]["forms_one_face"])
        self.assertIn("OVERLAP_NOT_AUTHORIZED", e2["revoked"]["codes"])
        self.assertEqual(e2["revoked"]["action"], "retract")
        self.assertTrue(e2["restored"]["forms_one_face"])
        self.assertEqual(e2["restored"]["install_status"], "ready")
        # Only one real approval was pulled; the other set stays installable.
        self.assertEqual(e2["other_sets_untouched"]["install_status"], "ready")

    def test_disable_one_hook(self) -> None:
        exp = run_experiments(self.pkg, self.display, self.base_dir)
        e3 = exp["experiment_3_disable_one_hook"]
        self.assertEqual(e3["disabled_hook"], "HOOK-BACK-01")
        # Both sets' pieces still compose one face physically.
        self.assertEqual(e3["forms_one_face_with_hook_off"], {"SET-NORMAL": True, "SET-A": True})
        # But only the front set is finally mounted; the back set is handed for viewing.
        self.assertEqual(e3["final_install_state"]["installed"], ["SET-NORMAL"])
        self.assertEqual(e3["final_install_state"]["not_mounted"], ["SET-A"])
        self.assertEqual(e3["install_with_hook_off"]["SET-A"]["action"], "handover_to_viewing")
        # Genuine capacity lost == the whole disabled side.
        self.assertEqual(e3["capacity"]["truly_unavailable_mm3"], 90000.0)
        self.assertEqual(e3["capacity"]["still_usable_mm3"], 90000.0)

    def test_preserve_frame_first_delivers_outside_at_T1(self) -> None:
        report = run_rack_plan(self.pkg, self.display, "preserve_frame_first", base_dir=self.base_dir)
        self.assertEqual(report["delivered_at_T1"], ["SET-NORMAL@SIDE-FRONT:full", "SET-A@SIDE-BACK:outside"])
        self.assertEqual(report["retained_eligibility"]["SET-A"]["at_T1"], "full_face_held")
        self.assertEqual(report["retained_eligibility"]["SET-A"]["at_T2"], "full_face_installed")
        self.assertEqual(report["permanent_net_loss_mm3"], 0)
        self.assertEqual(report["peak_deferral_mm3"], 90000.0)

    def test_pieces_first_defers_full_face_to_T2(self) -> None:
        report = run_rack_plan(self.pkg, self.display, "pieces_first", base_dir=self.base_dir)
        self.assertEqual(report["delivered_at_T1"], ["SET-NORMAL@SIDE-FRONT:full"])
        self.assertEqual(report["retained_eligibility"]["SET-A"]["at_T1"], "piece_level_only")
        self.assertEqual(report["retained_eligibility"]["SET-A"]["at_T2"], "full_face_installed")

    def test_compare_methods_conclusion(self) -> None:
        cmp = compare_methods(self.pkg, self.display, self.base_dir)
        self.assertEqual(cmp["preserve_frame_first"]["permanent_net_loss_mm3"], 0)
        self.assertEqual(cmp["pieces_first"]["permanent_net_loss_mm3"], 0)
        # Both deliver the normal order at T1.
        for method in ("preserve_frame_first", "pieces_first"):
            self.assertIn("SET-NORMAL@SIDE-FRONT:full", cmp[method]["delivered_at_T1"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
