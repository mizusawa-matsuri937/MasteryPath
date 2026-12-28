"""仅供隔离机器上的跨端时间边界验收。生产入口没有改时钟接口。"""

import argparse
from pathlib import Path

import uvicorn

from server.db import Database
from server.main import create_app
from server.review.schedule import parse_instant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clock-file", type=Path, required=True, help="带时区的 ISO 8601 文本")
    parser.add_argument("--database", type=Path, required=True, help="独立的合成测试数据库")
    parser.add_argument("--port", type=int, default=15185)
    args = parser.parse_args()
    if args.database.resolve() == Database().path:
        parser.error("请选用独立测试数据库。")

    def now():
        return parse_instant(args.clock_file.read_text(encoding="utf-8").strip())

    now()
    uvicorn.run(create_app(args.database, clock=now), host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
