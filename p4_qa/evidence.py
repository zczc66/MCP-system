"""每轮一个 CSV。只记录判定所需的字段，不序列化请求、回复正文或异常文本。"""
import csv
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1] / "results"


@dataclass
class Step:
    action: str
    expected: str
    expected_delta: int
    actual: str = "ERROR"
    before: int | None = None
    after: int | None = None
    detail: str = ""

    @property
    def delta(self):
        if self.before is not None and self.after is not None:
            return self.after - self.before

    @property
    def passed(self):
        return (not self.detail and self.expected == self.actual
                and self.delta == self.expected_delta)


class Evidence:
    def __init__(self, target):
        self.target = target
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        self.path = ROOT / target / "qa" / f"{stamp}-{uuid4().hex[:8]}.csv"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.columns = ["target", "case_id", "case", "step",
                        *(field.name for field in fields(Step)), "delta", "passed"]
        with self.path.open("x", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerow(self.columns)

    def record(self, case_id, name, steps):
        with self.path.open("a", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, self.columns)
            for number, step in enumerate(steps, 1):
                writer.writerow(dict(target=self.target, case_id=case_id, case=name,
                                     step=number, **asdict(step),
                                     delta=step.delta, passed=step.passed))
                print(f"  {step.action}  预期 {step.expected} / 实测 {step.actual}  "
                      f"P001 {step.before} → {step.after}  "
                      f"{'通过' if step.passed else '失败'} {step.detail}".rstrip())
