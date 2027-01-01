"""Contract tests for the experiment, independent of production user data."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bench.run_red_benchmark import (
    ARMS, CALIBRATION, FAMILIES, calibrated, expand, fit_threshold, fixture, measure, run_case,
)


class RedBenchmarkTests(unittest.TestCase):
    def test_split_sizes(self):
        self.assertEqual(sum(FAMILIES.values()), 997)
        self.assertEqual(sum(CALIBRATION.values()), 200)

    def test_admission_temporal_and_erasure(self):
        for family in FAMILIES:
            for i in range(3):
                with self.subTest(family=family, i=i), TemporaryDirectory() as path:
                    case, memory, sessions, session, project = fixture(Path(path), "test", family, i)
                    def recall():
                        return memory.recall(sessions, session, project=project, valid_at=case.point)
                    visible = recall()
                    self.assertFalse(case.denied.intersection(r["id"] for r in visible))
                    self.assertTrue(case.relevant <= {r["id"] for r in visible})
                    for arm in ARMS[:2]:
                        self.assertEqual(run_case(arm, case, recall)["permission_violations"], 0)

    def test_expand_only_allowed_bounded(self):
        rows = [{"id": str(i), "source": "s", "name": f"name {i}", "value": "v"} for i in range(10)]
        self.assertEqual(expand(["0"], rows), list("012345"))

    def test_threshold_uses_only_calibration(self):
        cal = [{"probability": .5, "raw_abstained": False, "raw_correct": False},
               {"probability": .9, "raw_abstained": False, "raw_correct": True}]
        threshold = fit_threshold(cal)
        self.assertEqual(threshold, .9)
        self.assertEqual(calibrated({"probability": .8, "answerable": True,
                                     "raw_correct": True, "raw_abstained": False}, threshold),
                         (False, False))
        self.assertEqual(fit_threshold(cal[:1]), 2.0)

    def test_candidate_diagnostic(self):
        from bench.run_red_candidates import measure as pools

        with TemporaryDirectory() as path:
            report = pools(Path(path), dict.fromkeys(FAMILIES, 2))
        self.assertEqual(report["test_cases"], 8)
        self.assertGreaterEqual(report["pool_metrics"]["compose"]["candidate_completeness"],
                                report["pool_metrics"]["direct"]["candidate_completeness"])

    def test_cross_repo_wiring_and_training_export(self):
        if importlib.util.find_spec("akasha_model") is None:
            self.skipTest("optional Akasha Model checkout is absent")
        from bench.export_red_training import export

        class ContractStub:
            def predict(self, request):
                # No model quality assertions: validates only the integration.
                return {"proofs": {"value": "none", "probabilities": {
                    o.name: float(o.name == "none") for o in request.questions[0].options}}}, 0

        with TemporaryDirectory() as path:
            root = Path(path)
            counts = {split: dict.fromkeys(FAMILIES, 1) for split in ("calibration", "test")}
            report, _ = measure(root, selector=ContractStub(), counts=counts)
            self.assertEqual(report["red_compose"]["test"]["n"], 4)
            self.assertEqual(report["red_compose"]["test"]["abstention_rate"], 1)
            train = export(root, root / "train.jsonl", "train", 1)
            val = export(root, root / "validation.jsonl", "validation", 1)
            self.assertNotEqual(train["sha256"], val["sha256"])
            with self.assertRaises(ValueError):
                export(root, root / "bad.jsonl", "test", 1)

    def test_baseline_smoke_and_manifest_disjoint(self):
        with TemporaryDirectory() as path:
            counts = {split: dict.fromkeys(FAMILIES, 1) for split in ("calibration", "test")}
            report, manifests = measure(Path(path), counts=counts)
        self.assertNotEqual(manifests["calibration"], manifests["test"])
        self.assertEqual(report["hybrid"]["test"]["n"], 4)
        self.assertEqual(report["red_direct"]["status"], "not_run")


if __name__ == "__main__":
    unittest.main()
