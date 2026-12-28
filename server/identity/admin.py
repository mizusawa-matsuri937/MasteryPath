"""部署管理员初始化。禁止从命令行位置参数读取口令。"""

import argparse
import getpass
import sys

from pydantic import ValidationError

from server.context import ApiError, system_time
from server.db import Database
from server.migrate import migrate

from .accounts import create
from .passwords import Registration, encode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["create"])
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--database")
    parser.add_argument("--password-stdin", action="store_true")
    args = parser.parse_args()
    if args.password_stdin:
        password = sys.stdin.readline(132).rstrip("\r\n")
    else:
        password = getpass.getpass("请设置管理员密码：")
        if password != getpass.getpass("请再次输入："):
            parser.error("两次输入不一致。")
    try:
        data = Registration(username=args.username, displayName=args.display_name, password=password)
        digest = encode(data.password)
        database = Database(args.database)
        migrate(database)
        with database.transaction(write=True) as db:
            create(db, data, digest, system_time(), admin=True)
    except ValidationError:
        parser.error("账号、显示名或密码不符合要求。")
    except ApiError as exc:
        parser.error(exc.message)
    print("管理员已创建。")


if __name__ == "__main__":
    main()
