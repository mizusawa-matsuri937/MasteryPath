"""在本地识别课件中的目录结构。仅生成可修订草稿，不调用模型或重做 OCR。"""

import re
from sqlite3 import Connection

from pydantic import Field, model_validator

from server.context import ApiError, denied
from server.inputs import Input, ObjectId
from server.versions import original_bytes, require_source, unavailable

from .protection import overlap

MAX_TEXT = 100_000
_TYPE = re.compile(r"[\[【](记忆|流程|概念|设计)[\]】]$")
_CHAPTER = re.compile(r"第\s*[一二三四五六七八九十百零〇\d]+\s*章|\d+[、.]\s+\S")
_SECTION = re.compile(r"第\s*[一二三四五六七八九十百零〇\d]+\s*节|\d+\.\d+\s+\S")
_POINT = re.compile(r"^(?:[-*+•·]\s*|\d+\.\d+\.\d+\s+|知识点[：:]\s*)")


class Outline(Input):
    text: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT, pattern=r"^[^\x00]*$")
    versionId: ObjectId | None = None

    @model_validator(mode="after")
    def single_source(self):
        if (self.text is None) == (self.versionId is None):
            raise ValueError("请选择一份本班课件或粘贴目录。")
        return self


def course_outline(db: Connection, learner: str, course: str, version_id: str) -> str:
    version = require_source(db, learner, version_id)
    if not db.execute(
        """SELECT 1 FROM course_libraries c
           JOIN scope_libraries s ON s.library_id=c.library_id AND s.scope_id=c.course_id
           WHERE c.course_id=? AND c.library_id=?""",
        (course, version["library_id"]),
    ).fetchone():
        raise denied()
    if version["status"] != "READY" or version["active_version_id"] != version_id:
        raise unavailable()

    if version["media_type"] == "application/pdf":
        # 同页用实际相邻内容去除重叠，保留跨段标题。不同页不拼接成同一标题。
        rows = db.execute(
            "SELECT text,page FROM chunks WHERE version_id=? AND live=1 ORDER BY ordinal", (version_id,)
        )
        parts, length = [], 0
        previous, page = "", None
        for chunk, number in rows:
            part = chunk[overlap(previous, chunk) :] if number == page else "\n" + chunk
            parts.append(part)
            length += len(part)
            if length >= MAX_TEXT:
                break
            previous, page = chunk, number
        return "".join(parts)[:MAX_TEXT]
    content = original_bytes(db, version_id)
    encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        return content.decode(encoding)[:MAX_TEXT]
    except UnicodeError as exc:
        raise unavailable() from exc


def _container(nodes: list[dict], title: str, children: str) -> dict:
    matches = [node for node in nodes if node["title"] == title]
    if len(matches) > 1:
        raise ApiError(422, "AMBIGUOUS_OUTLINE", "同层存在重名章或节，请先区分名称。")
    if matches:
        return matches[0]
    if len(nodes) >= (200 if children == "sections" else 1000):
        raise ApiError(422, "CATALOG_TOO_LARGE", "每门课最多保存 200 章、1000 节。")
    node = {"title": title, children: []}
    nodes.append(node)
    return node


def _point(section: dict, name: str, kind: str = "概念") -> None:
    if match := _TYPE.search(name):
        kind = match[1]
        name = name[: match.start()].strip()
    if not any(point["name"] == name for point in section["points"]):
        if len(section["points"]) >= 500:
            raise ApiError(422, "CATALOG_TOO_LARGE", "每节最多保存 500 个知识点。")
        section["points"].append({"name": name, "type": kind, "active": True})


def add_outline(chapters: list[dict], text: str) -> None:
    """同名层级合并，保留既有点的标识、停用状态与个人进度。忽略课件的普通正文。"""
    chapter = section = None
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if match := re.fullmatch(r"(#{1,3})\s+(.+)", line):
            level, title = len(match[1]), match[2].strip()
        elif "\t" in line or line.count("/") in (2, 3) and "://" not in line:
            parts = [part.strip() for part in line.split("\t" if "\t" in line else "/")]
            if len(parts) not in (3, 4) or not all(parts):
                raise ApiError(422, "INVALID_OUTLINE", f"第 {number} 行请按章、节、知识点填写。")
            chapter = _container(chapters, parts[0], "sections")
            section = _container(chapter["sections"], parts[1], "points")
            _point(section, *parts[2:])
            continue
        elif _CHAPTER.match(line):
            level, title = 1, line
        elif _SECTION.match(line):
            level, title = 2, line
        elif _POINT.match(line):
            level, title = 3, _POINT.sub("", line).strip()
        else:
            continue
        if level == 1:
            chapter = _container(chapters, title, "sections")
            section = None
        elif chapter is not None:
            if level == 2:
                section = _container(chapter["sections"], title, "points")
            else:
                if section is None:
                    section = _container(chapter["sections"], "知识点", "points")
                _point(section, title)
    if chapter is None:
        raise ApiError(
            422, "INVALID_OUTLINE", "未识别到目录。请粘贴“章名 / 节名 / 知识点”或 Markdown 标题。"
        )
