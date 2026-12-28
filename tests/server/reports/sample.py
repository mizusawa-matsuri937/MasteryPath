"""只用临时合成库生成可重复核对的个人 PDF，不读取真实数据。"""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from server.db import Database
from server.migrate import migrate
from server.reports.pdf import render_personal
from server.reports.statistics import personal
from server.reports.windows import Window

from .history import END, answer, instant, mistake, seed


def sample_report() -> dict:
    with TemporaryDirectory() as tmp:
        storage = Database(Path(tmp) / "sample.sqlite3")
        migrate(storage)
        with storage.transaction(write=True) as db:
            seed(db)
            for index, events in enumerate(["+++++", "++++", "+-++", "+++", "++", "+"]):
                for step, char in enumerate(events):
                    answer(
                        db,
                        "s1",
                        f"p{index + 1}",
                        instant(26 + step, 18, index),
                        "correct" if char == "+" else "incorrect",
                    )
            for cause in ("审题不清", "审题不清", "概念不清", "审题不清", "概念不清", "计算失误"):
                mistake(db, "s1", cause, instant(28))
        with storage.transaction() as db:
            return personal(db, "s1", "alpha", Window.dates("2026-12-24", "2026-12-30", END))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    target = parser.parse_args().output
    data = render_personal(sample_report())
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as f:
        f.write(data)
    print("已生成合成报告", len(data), "字节。")
