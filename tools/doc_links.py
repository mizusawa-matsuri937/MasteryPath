"""检查当前交付树内 Markdown 的相对引用，忽略外部 URL。"""

import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import unquote


def check_markdown_links(root: Path, files: Iterable[Path]) -> str:
    root = root.resolve()
    docs = {f for f in files if f.suffix.lower() == ".md"}
    for name in ("README.md", "AGENTS.md"):
        if Path(name) not in docs:
            raise ValueError((name, "基础文档缺失"))
    headings: dict[Path, set[str]] = {}
    checked = 0
    for relative in sorted(docs):
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file():
            raise ValueError((str(relative), "文档路径异常"))
        for href in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            if href.startswith(("http://", "https://", "mailto:")):
                continue
            rel, _, key = unquote(href).partition("#")
            other = (path.parent / rel).resolve() if rel else path
            if root not in other.parents or not other.exists():
                raise ValueError((str(relative), href, "引用文件不存在或超出项目目录"))
            if key:
                if other not in headings:
                    names = re.findall(r"^#{1,6} (.+)$", other.read_text(encoding="utf-8"), re.MULTILINE)
                    headings[other] = {
                        re.sub(r"[^\w -]", "", h.lower()).strip().replace(" ", "-") for h in names
                    }
                if key not in headings[other]:
                    raise ValueError((str(relative), href, "无此标题"))
            checked += 1
    return f"本地引用 {checked} 处均可定位"
