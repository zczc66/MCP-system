"""仅在临时目录构造小型 CSV，测试离线复核与失败处理。"""
import hashlib
import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from .measure import experiment
from .profile import STAGES, stage_summary
from .stats import TARGETS, TOOLS, read_csv, recompute, verify_sources, write_csv


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root, rev = experiment(TARGETS, 1, 0, 2, Path(tmp.name) / "run")
        self.root = root
        self.env = json.loads((root / "environment.json").read_text(encoding="utf-8"))
        keys = [dict(round=1, tool=t, sample=i) for t in TOOLS for i in (1, 2)]
        for target in TARGETS:
            (root / target).mkdir()
            write_csv(root / target / "round-01.csv", [
                dict(k, target=target, revision=rev, elapsed_ns=1000, code="OK", success=1)
                for k in keys])
            write_csv(root / target / "counts-01.csv", [
                dict(target=target, round=1, tool=t, before=0, after_warmup=0, after=n,
                     warmup_expected=0, measured_expected=n, passed=True)
                for t, n in zip(TOOLS, (0, 2))])
        self.stages = root / "profile"
        self.stages.mkdir()
        for mode in ("secure", "reuse", "optimized"):
            write_csv(self.stages / f"{mode}.csv", [
                dict(k, target=mode, **{s + "_ns": 1000 for s in STAGES}) for k in keys])

    def test_check_manifest_and_prefer_recorded_source(self):
        name = "p5_bench/stats.py"
        files = self.env["source_sha256"]
        files[name] = hashlib.sha256(b"# old\n").hexdigest()
        with self.assertRaisesRegex(ValueError, "revision"):
            verify_sources(self.root, self.env)
        self.env["revision"] = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:16]
        with self.assertWarnsRegex(UserWarning, name):
            verify_sources(self.root, self.env)
        saved = self.root / "recorded-source" / name
        saved.parent.mkdir(parents=True)
        saved.write_bytes(b"# old\r\n")
        verify_sources(self.root, self.env)
        saved.write_bytes(b"# different")
        with self.assertRaisesRegex(ValueError, "归档源码"):
            verify_sources(self.root, self.env)

    def test_reject_unsafe_manifest_name(self):
        for key in ("../outside.py", "kit/../outside.py", r"kit\outside.py", "C:/outside.py"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "无效源码清单"):
                verify_sources(self.root, dict(self.env, source_sha256={key: "0" * 64}))

    def test_bad_manifest_isolates_all_old_outputs(self):
        recompute(self.root)
        path = self.root / "environment.json"
        self.env["revision"] = "invalid"
        path.write_text(json.dumps(self.env), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "revision"):
            recompute(self.root)
        backup, = self.root.glob("previous-*")
        for name in ("summary.csv", "rounds.csv", "comparison.csv", "latency.svg"):
            self.assertFalse((self.root / name).exists())
            self.assertTrue((backup / name).exists())

    def test_reject_invalid_stage_rows(self):
        path = self.stages / "secure.csv"
        rows = read_csv(path)
        for change in (dict(sample=2), dict(round=0), dict(target="reuse"), dict(claim_ns=-1)):
            write_csv(path, [dict(rows[0], **change), *rows[1:]])
            with self.subTest(change=change), self.assertRaises(ValueError):
                stage_summary(self.stages)

    def test_recompute_stages_and_isolate_stale_outputs(self):
        recompute(self.root)
        self.assertTrue((self.root / "latency.svg").is_file())
        self.assertEqual(len(read_csv(self.stages / "stages.csv")), 6)
        path = self.stages / "reuse.csv"
        write_csv(path, read_csv(path)[1:])
        with self.assertRaisesRegex(ValueError, "分段样本数量"):
            recompute(self.root)
        backup, = self.root.glob("previous-*")
        for p in (self.stages / "stages.csv", self.root / "comparison.csv", self.root / "latency.svg"):
            self.assertFalse(p.exists())
            self.assertTrue((backup / p.name).is_file())
        self.assertEqual(len(read_csv(path)), 3)

    def test_failed_sample_keeps_diagnostics_without_old_chart(self):
        recompute(self.root)
        path = self.root / "baseline/round-01.csv"
        rows = read_csv(path)
        rows[0].update(success=0, code="ERROR_TimeoutError")
        write_csv(path, rows)
        with self.assertRaisesRegex(ValueError, "存在失败样本"):
            recompute(self.root)
        self.assertFalse((self.root / "latency.svg").exists())
        self.assertFalse((self.root / "comparison.csv").exists())
        self.assertEqual(read_csv(self.root / "summary.csv")[0]["failures"], "1")
