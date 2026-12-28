import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[3]


def modules():
    return json.loads((ROOT / "fixtures/m2/learning.json").read_text())["map"]["response"]["modules"]


def test_draft_preserves_unambiguous_ids_and_never_changes_saved_map(lab):
    expected = modules()
    lab.model.outputs = [json.dumps({"modules": expected})]
    response = lab.client.post("/maps/draft", json={"scopeId": "p"})
    assert response.status_code == 200
    draft = response.json()
    assert draft["revision"] == 1 and len(draft["modules"]) == 3
    assert draft["modules"][0]["id"] == "m"
    assert draft["modules"][0]["points"][0]["id"] == "pt"
    with lab.store.transaction() as db:
        assert db.execute("SELECT count(*) FROM modules").fetchone()[0] == 1
        assert db.execute("SELECT revision FROM paths WHERE id='p'").fetchone()[0] == 1


@pytest.mark.parametrize(
    "bad", ["too_short", "too_long", "missing", "fake_type", "fake_id", "duplicate"]
)
def test_invalid_draft_fails_explicitly(lab, bad):
    samples = modules()
    if bad == "too_short":
        samples = samples[:2]
    elif bad == "too_long":
        samples[0]["points"] *= 3
    elif bad == "missing":
        samples[0]["title"] = "   "
    elif bad == "fake_type":
        samples[0]["points"][0]["type"] = "自定义"
    elif bad == "fake_id":
        samples[0]["points"][0]["id"] = "other"
    else:
        samples[1] = samples[0]
    lab.model.outputs = [json.dumps({"modules": samples})] * 2
    result = lab.client.post("/maps/draft", json={"scopeId": "p"})
    assert result.status_code == 422 and result.json()["code"] == "INVALID_DRAFT"
    assert len(lab.model.calls) == 2
    assert lab.client.post("/maps/draft", json={"scopeId": "p"}).status_code == 503


def test_edit_during_draft_prevents_stale_write(lab):
    def change():
        with lab.store.transaction(write=True) as db:
            db.execute("UPDATE paths SET revision=revision+1 WHERE id='p'")
        return json.dumps({"modules": modules()})

    lab.model.outputs = [change]
    assert lab.client.post("/maps/draft", json={"scopeId": "p"}).status_code == 409
    assert lab.client.post("/maps/draft", json={"scopeId": "unknown"}).status_code == 403


def test_m3_template_is_plain_safe_and_covers_all_types():
    path = ROOT / "fixtures/m3/question-bank-template.xlsx"
    with ZipFile(path) as archive:
        assert not any(
            n.startswith("xl/externalLinks") or n.endswith(".bin") or n == "docProps/core.xml"
            for n in archive.namelist()
        )
    with path.open("rb") as stream:
        book = load_workbook(stream)
    assert book.sheetnames == ["题库"] and book.active.freeze_panes == "A2"
    header, *rows = list(book.active.values)
    assert header == (
        "知识点",
        "题型",
        "题干",
        "选项A",
        "选项B",
        "选项C",
        "选项D",
        "答案",
        "解析",
        "提示",
    )
    assert [r[1] for r in rows] == ["单选题", "简答题", "开放题"]
    assert all(r[0] == "进程调度" and r[2] and r[7] and r[8] and r[9] for r in rows)
    assert rows[0][7] == "B" and rows[0][4] == "就绪" and len(set(rows[0][3:7])) == 4
    assert all(not any(r[3:7]) for r in rows[1:])
    assert all(cell.data_type not in {"e", "f"} for row in book.active for cell in row)
    assert book.active.data_validations.dataValidation[0].formula1 == '"单选题,简答题,开放题"'
    book.close()
