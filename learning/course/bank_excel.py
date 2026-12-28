"""Excel 预检只读取题库的纯文本单元格。先限制容器和 XML，再由 openpyxl 解析。"""

import re
from io import BytesIO
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import iterparse
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from server.db import ROOT

TEMPLATE = ROOT / "fixtures/m3/question-bank-template.xlsx"
MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_UPLOAD = 5 * 1024 * 1024
MAX_ROW = 1001
HEADER = ("知识点", "题型", "题干", "选项A", "选项B", "选项C", "选项D", "答案", "解析", "提示")
TYPE_LIST = '"单选题,简答题,开放题"'
_FORBIDDEN = re.compile(
    r"macro|vba|activex|external(?:link|reference|data|book)|oleobject|embedding|ddelink|"
    r"attachedtoolbars|connection|querytable|webpr|customui",
    re.IGNORECASE,
)
_URI = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|[/\\]{2})", re.IGNORECASE)
_CELL = re.compile(r"([A-J])([1-9]\d{0,3})")


class InvalidSheet(Exception):
    def __init__(self, message: str, row: int = 1):
        super().__init__(message)
        self.row = row


def _check_xml(stream, problems: dict[int, str]) -> None:
    row = column = count = depth = 0
    for event, node in iterparse(stream, events=("start", "end"), forbid_dtd=True):
        tag = node.tag.rsplit("}", 1)[-1]
        if event == "end":
            if tag == "formula1" and (node.text or "").strip() != TYPE_LIST:
                raise InvalidSheet("仅可保留模板的题型下拉菜单，请移除其他公式。")
            # Excel 保存筛选器、打印区域时可自动创建纯范围名称。
            if tag == "definedName" and not re.fullmatch(
                r"'?题库'?!\$[A-J]\$\d+:\$[A-J]\$\d+", node.text or ""
            ):
                raise InvalidSheet("工作簿包含名称公式或外部引用，请粘贴纯文本到新模板。")
            depth -= 1
            node.clear()
            continue
        depth += 1
        count += 1
        if depth > 64 or count > 150_000:
            raise InvalidSheet("工作簿结构过大，请复制题目到新模板。")
        if _FORBIDDEN.search(tag + node.get("Type", "") + node.get("ContentType", "")):
            raise InvalidSheet("工作簿含宏、外链或嵌入对象，请使用纯文本模板。")
        if tag == "Relationship":
            target = node.get("Target", "").strip()
            if node.get("TargetMode", "").lower() == "external" or _URI.match(target):
                raise InvalidSheet("请移除工作簿中的外部链接。")
        elif tag == "hyperlink":
            match = _CELL.fullmatch(node.get("ref", ""))
            raise InvalidSheet("请移除超链接，仅保留纯文本。", int(match[2]) if match else 1)
        elif tag == "row":
            position = int(node.get("r", row + 1))
            if position <= row or position > MAX_ROW:
                raise InvalidSheet("请按顺序填写第 2 至 1001 行，每行一题。", max(1, position))
            row, column = position, 0
        elif tag == "c":
            # 不信任工作簿申报的可见区域，避免跳过超范围、乱序及重复单元格。
            coord = _CELL.fullmatch(node.get("r", ""))
            if not coord or int(coord[2]) != row or ord(coord[1]) <= column:
                raise InvalidSheet("每行仅使用模板的 A 到 J 列，不能重复或错位。", row or 1)
            column = ord(coord[1])
        elif tag == "f":
            if not row:
                raise InvalidSheet("工作簿中不能包含公式。")
            problems[row] = "请移除公式，题目和判分依据须为纯文本。"
        elif tag in {"formula", "formula2", "calculatedColumnFormula", "totalsRowFormula"}:
            raise InvalidSheet("工作簿中不能包含公式。")


def _check_archive(content: bytes, problems: dict[int, str]) -> None:
    with ZipFile(BytesIO(content)) as archive:
        files = archive.infolist()
        if len(files) > 128 or sum(entry.file_size for entry in files) > 20 * 1024 * 1024:
            raise InvalidSheet("工作簿解压后过大，请拆分题目或使用新模板。")
        names = set()
        for entry in files:
            name = entry.filename.casefold()
            if entry.is_dir():
                continue
            if (
                entry.flag_bits & 1
                or name in names
                or _FORBIDDEN.search(name)
                or not name.endswith((".xml", ".rels"))
                or ".." in name
                or "\\" in name
            ):
                raise InvalidSheet("请使用未加密、无宏、无外链或附件的 .xlsx 模板。")
            names.add(name)
            with archive.open(entry) as stream:
                _check_xml(stream, problems)


def _read(content: bytes) -> tuple[dict, dict]:
    rows, problems = {}, {}
    _check_archive(content, problems)
    book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    try:
        if (
            book.sheetnames != ["题库"]
            or len(book.worksheets) != 1
            or book.active.sheet_state != "visible"
        ):
            raise InvalidSheet("请只保留一个可见的“题库”工作表。")
        sheet = book["题库"]
        sheet.reset_dimensions()
        for number, cells in enumerate(sheet.iter_rows(max_col=len(HEADER)), 1):
            if number in problems:
                continue
            values = []
            for cell in cells:
                value = cell.value
                if value is None:
                    values.append("")
                elif (
                    cell.data_type in {"e", "f"}
                    or not isinstance(value, str)
                    or value.strip().startswith("=")
                ):
                    problems[number] = "仅可填写纯文本，不能包含公式、数值、日期或错误单元格。"
                    break
                else:
                    values.append(value.strip())
            if number not in problems and any(values):
                rows[number] = tuple(values)
    finally:
        book.close()
    if rows.pop(1, None) != HEADER:
        problems.setdefault(1, "请保留模板首行“知识点”至“提示”的十列表头及顺序。")
    if not rows and not problems:
        problems[2] = "请从第 2 行开始填写至少一道题。"
    return rows, problems


def read_rows(filename: str, content: bytes) -> tuple[dict[int, tuple[str, ...]], dict[int, str]]:
    if Path(filename).suffix.lower() != ".xlsx":
        return {}, {1: "请使用 .xlsx 题库模板。"}
    if len(content) > MAX_UPLOAD:
        return {}, {1: "题库文件不得超过 5 MiB。"}
    try:
        return _read(content)
    except InvalidSheet as exc:
        return {}, {exc.row: str(exc)}
    except (
        BadZipFile,
        CompressionError,
        DefusedXmlException,
        ParseError,
        InvalidFileException,
        ValueError,
        TypeError,
        LookupError,
        OverflowError,
        AttributeError,
        OSError,
        RuntimeError,
        EOFError,
    ):
        return {}, {1: "无法安全读取工作簿，请检查文件并使用未加密的原始模板重试。"}
