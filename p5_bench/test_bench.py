"""采样、异常处理、汇总与绘图边界。测试数据均在临时目录。"""
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from kit.contract import PROJECT, QUERY, WRITE, Reply
from kit.mocks import open_mock
from .measure import collect, experiment, measure_round, sample
from .plot import render
from .stats import TARGETS, TOOLS, metrics, read_csv, summarize, write_csv


class MeasurementTests(unittest.IsolatedAsyncioTestCase):
    async def test_warmups_do_not_enter_samples(self):
        async with open_mock() as lab:
            requests = []

            async def observe(req):
                requests.append(req)
                return await lab.send(req)

            rows, counts = await measure_round(replace(lab, send=observe), WRITE, 4, 2)
            self.assertEqual(len({r.auth.nonce for r in requests}), 6)
            self.assertEqual(len(rows), 4)
            self.assertTrue(counts["passed"])
            self.assertEqual(counts["after_warmup"], 2)
            self.assertEqual(lab.count_reports(PROJECT), 6)

    async def test_reject_invalid_success_and_timeout(self):
        async def invalid(req):
            return Reply("OK", {"report_id": True})

        async def timeout(req):
            raise TimeoutError("do not log this payload")

        async with open_mock() as lab:
            for fn, expected in ((invalid, "INVALID_REPLY"), (timeout, "ERROR_TimeoutError")):
                row = await sample(replace(lab, send=fn), WRITE)
                self.assertEqual(row["success"], 0)
                self.assertEqual(row["code"], expected)
                self.assertNotIn("payload", str(row))

    async def test_missing_database_write_fails_batch(self):
        async def no_write(req):
            return Reply("OK", {"report_id": 1})
        async with open_mock() as lab:
            _, counts = await measure_round(replace(lab, send=no_write), WRITE, 1, 0)
            self.assertFalse(counts["passed"])

    async def test_summary_rejects_bad_counts_and_duplicate_samples(self):
        with TemporaryDirectory() as tmp:
            root, revision = experiment(["mock"], 1, 1, 2, Path(tmp) / "smoke")
            async with open_mock() as lab:
                await collect(lab, "mock", root, revision, 1, 1, 2)
            self.assertEqual([r["total"] for r in summarize(root)], [2, 2])
            raw = root / "mock" / "round-01.csv"
            rows = read_csv(raw)
            write_csv(raw, rows + rows[:1])
            with self.assertRaises(ValueError):
                summarize(root)
            write_csv(raw, rows)
            path = root / "mock" / "counts-01.csv"
            counts = read_csv(path)
            counts[1]["after"] = "0"
            write_csv(path, counts)
            with self.assertRaises(ValueError):
                summarize(root)


class SummaryTests(unittest.TestCase):
    def test_p95_no_hidden_failures(self):
        rows = [dict(success=1, elapsed_ns=i*1000000) for i in range(1, 21)]
        rows.append(dict(success=0, elapsed_ns=999000000))
        result = metrics(rows)
        self.assertEqual((result["mean_ms"], result["p95_ms"]), (10.5, 19.0))
        self.assertEqual(result["failure_rate"], 1/21)
        self.assertIsNone(metrics(rows[-1:])["mean_ms"])
        self.assertIsNone(metrics(rows[-1:])["p95_ms"])

    def test_plot_only_complete_real_groups(self):
        rows = [dict(tool=tool, target=target, mean_ms=1.5, p95_ms=2, total=20, failures=0)
                for target in TARGETS for tool in TOOLS]
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "test.svg"
            render(rows, output)
            self.assertTrue(ElementTree.parse(output).getroot().tag.endswith("svg"))
            for bad in (rows[1:], rows + rows[:1], [dict(rows[0], target="mock"), *rows[1:]],
                        [dict(rows[0], failures=1), *rows[1:]]):
                with self.assertRaises(ValueError):
                    render(bad, output)
