"""检查本地协作文件和 M1 合成输入，无网络、无第三方依赖。"""
import json
import re
from collections import Counter
from urllib.parse import unquote

from make_handouts import ROOT, make_pdf


def require(condition, context):
    if not condition:
        raise ValueError(context)


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def check_links():
    files = [ROOT / "README.md", ROOT / "AGENTS.md"]
    files.extend(sorted((ROOT / "docs").glob("*.md")))
    files.extend(sorted((ROOT / "contracts").glob("*.md")))
    files.extend(sorted((ROOT / "deploy").glob("*.md")))
    files.extend(sorted((ROOT / "evidence").rglob("*.md")))
    checked = 0
    for path in files:
        for href in re.findall(r"\]\(([^)]+)\)", read(path)):
            if href.startswith(("http://", "https://", "mailto:")):
                continue
            rel, _, key = unquote(href).partition("#")
            other = (path.parent / rel).resolve() if rel else path
            require(other.exists() and ROOT in other.parents, (path.name, href))
            if key:
                headings = re.findall(r"^#{1,6} (.+)$", read(other), re.MULTILINE)
                ids = {re.sub(r"[^\w -]", "", h.lower()).strip().replace(" ", "-") for h in headings}
                require(key in ids, (path.name, href, "无此标题"))
            checked += 1
    print(f"本地引用 {checked} 处均可定位")


def check_plan():
    tasks, spec = read("docs/tasks.md"), read("docs/spec.md")
    packages = re.findall(
        r"^\| \[M(\d+)\].*?\| \[(DEV-\d+)\].*?\| \[#(\d+)\].*?\|.*?\| part(\d) / part(\d) \|$",
        tasks, re.MULTILINE)
    rows = {(m, owner) for m, _, _, owner, _ in packages}
    expected = {(str(m), str(owner)) for m in range(1, 6) for owner in range(1, 4)}
    require(rows == expected and len(rows) == len(packages), "阶段与分工有遗漏或重复")
    require(len({r[2] for r in packages}) == len(rows), "Issue 编号重复")
    require(len({r[1] for r in packages}) == len(rows), "工作包编号重复")
    for m, dev, number, owner, reviewer in packages:
        require(int(reviewer) == int(owner) % 3 + 1, dev)
        require(tasks.count(f"### {dev}\n") == 1, dev)
        require(f"### {dev}\n" in read("docs/decisions.md"), dev)
        section = tasks.split(f"### {dev}\n")[1].split("\n### ")[0]
        for label in (f"#{number}]", f"`part{owner}`", f"复核 `part{reviewer}`", "独立检查", "后续交接"):
            require(label in section, (dev, label))
    cases = re.findall(r"^\| S\d [^|]*\| (UC-\w+) ", spec, re.MULTILINE)
    tests = re.findall(r"^\| (T-[A-Z]+) \|", spec, re.MULTILINE)
    require(len(set(cases)) == len(cases) == 21, cases)
    require(len(set(tests)) == len(tests) == 10 and all(t in tasks for t in tests), tests)
    require(re.findall(r"^\| (P\d) \|", spec, re.MULTILINE) == [f"P{i}" for i in range(1,7)], "性能场景")
    print(f"{len(cases)} 个用例，{len(tests)} 组验收，{len(packages)} 项任务，分工 {dict(Counter(r[3] for r in packages))}")


def check_fixtures():
    sample = json.loads(read("fixtures/m1.json"))
    http = sample["http"]
    old, new = (http[key]["body"] for key in ("create", "saved"))
    require(old["id"] == new["id"] and new["revision"] == old["revision"] + 1, "编辑版本")
    require(not old["modules"] and new["modules"][0]["points"][0]["active"], "空路径到首个知识点")
    for key, status in (("conflict",409), ("forbidden",403), ("blank",422), ("uploadError",422)):
        require(http[key]["status"] == status, key)
    late = sample["lateResult"]
    require(late["incoming"]["versionId"] != late["latestCandidateId"] == late["expectActive"], "晚到候选")
    docs = {row["versionId"]: row for row in sample["documents"]}
    expected = {version for version, row in docs.items() if row["status"] == "READY"
                and row["libraryId"] in sample["actors"]["alice"]["readableLibraries"]}
    retrieval = sample["retrieval"]
    require(expected == set(retrieval["allowedVersionIds"]) == {"v3"}, "当前可读版本")
    require({h["versionId"] for h in retrieval["fallback"]["hits"]} == expected, "回退范围")
    ref = sample["oldCitation"]
    require(all(docs[ref["versionId"]][k] == v for k,v in ref.items()), "历史引用定位")
    for d in docs.values():
        data = make_pdf(d["page"], d["text"])
        require(data.count(b"/Type /Page ") == d["page"] and data.endswith(b"%%EOF\n"), d["file"])
    require(docs["v1"]["page"] == 8 and docs["v3"]["page"] == 10, "讲义页码")
    print("M1 样例结构与预期一致。业务实现、性能和线上资源另行验证。")


if __name__ == "__main__":
    check_links()
    check_plan()
    check_fixtures()
