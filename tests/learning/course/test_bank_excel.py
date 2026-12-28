from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook, load_workbook

from learning.course.bank_excel import HEADER, MAX_UPLOAD, TEMPLATE, read_rows


def workbook(*rows):
    book = Workbook()
    book.active.title = "题库"
    book.active.append(HEADER)
    for row in rows:
        book.active.append(row)
    return save(book)


def save(book):
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def altered(path, change):
    result = BytesIO()
    with ZipFile(TEMPLATE) as source, ZipFile(result, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            target.writestr(name, change(data) if path == name else data)
        if path not in source.namelist():
            target.writestr(path, change(b""))
    return result.getvalue()


def test_committed_template_roundtrip_preserves_row_numbers_and_question_types():
    raw = TEMPLATE.read_bytes()
    rows, errors = read_rows(TEMPLATE.name, raw)
    assert not errors
    assert list(rows) == [2, 3, 4] and [row[1] for row in rows.values()] == [
        "单选题",
        "简答题",
        "开放题",
    ]
    assert read_rows("roundtrip.xlsx", save(load_workbook(TEMPLATE))) == (rows, {})
    content = workbook([], [], ["进程调度", "开放题", "请举例说明。"])
    parsed, problems = read_rows("sample.XLSX", content)
    assert not problems and list(parsed) == [4]
    assert parsed[4][3:] == ("",) * 7


@pytest.mark.parametrize(
    ("address", "value", "message"),
    [
        ("C2", "=1+1", "公式"),
        ("D3", "#REF!", "纯文本"),
        ("B3", 15, "纯文本"),
        ("H3", "   =1+1", "纯文本"),
        ("K4", "多余信息", "A 到 J"),
        ("C1002", "多余题目", "1001 行"),
        ("C1", "题目", "表头"),
    ],
)
def test_unsafe_cells_have_locations(address, value, message):
    book = load_workbook(TEMPLATE)
    book.active[address] = value
    _, problems = read_rows("test.xlsx", save(book))
    assert message in problems[int(address[1:])]


def test_hidden_tabs_hyperlinks_and_non_template_formats():
    book = load_workbook(TEMPLATE)
    book.create_sheet("另一个表").sheet_state = "hidden"
    assert read_rows("test.xlsx", save(book))[1]
    book = load_workbook(TEMPLATE)
    book.active["C3"].hyperlink = "https://example.invalid/"
    assert "链接" in read_rows("test.xlsx", save(book))[1][3]
    assert read_rows("test.xlsm", TEMPLATE.read_bytes())[1]
    assert read_rows("test.xlsx", b"bad file")[1]
    assert read_rows("test.xlsx", b"x" * (MAX_UPLOAD + 1))[1]
    assert read_rows("test.xlsx", workbook())[1][2]


@pytest.mark.parametrize(
    ("path", "change"),
    [
        ("xl/vbaProject.bin", lambda _: b"synthetic"),
        ("xl/workbook.xml", lambda xml: xml.replace(b"utf-8", b"unknown-encoding")),
        ("xl/connections.xml", lambda _: b"<connections/>"),
        ("xl/queryTables/queryTable1.xml", lambda _: b"<queryTable/>"),
        ("xl/externalLinks/externalLink1.xml", lambda _: b"<externalLink/>"),
        ("xl/workbook.xml", lambda xml: b"<!DOCTYPE xml>" + xml.split(b"?>", 1)[1]),
        ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b"<x:formula1>", b"<x:formula1>1+")),
        (
            "xl/_rels/workbook.xml.rels",
            lambda xml: xml.replace(b"Target=", b'TargetMode="External" Target=', 1),
        ),
        (
            "[Content_Types].xml",
            lambda xml: xml.replace(b"sheet.main+xml", b"sheet.macroEnabled.main+xml"),
        ),
    ],
)
def test_archive_metadata_and_linked_content_never_import(path, change):
    rows, problems = read_rows("test.xlsx", altered(path, change))
    assert rows == {} and list(problems) == [1]
