from pathlib import Path

import pytest

from tools.package_delivery import _check_archive_links


def documentation(root: Path, link: str) -> None:
    (root / "README.md").write_text("[开发手册](web/README.md)", encoding="utf-8")
    (root / "AGENTS.md").touch()
    (root / "web").mkdir()
    (root / "web/README.md").write_text(link, encoding="utf-8")
    (root / "notes.md").write_text("## 课程 01\n", encoding="utf-8")


def test_archive_checks_links_in_client_readmes(tmp_path):
    documentation(tmp_path, "[课程](../notes.md#课程-01) [线上](https://example.org/)")
    assert "2 处" in _check_archive_links(tmp_path)


@pytest.mark.parametrize("target", ["missing.md", "../notes.md#课程-02", "../../outside.md"])
def test_broken_module_links_fail_offline(tmp_path, target):
    documentation(tmp_path, f"[课程]({target})")
    with pytest.raises(ValueError, match="README.md"):
        _check_archive_links(tmp_path)
