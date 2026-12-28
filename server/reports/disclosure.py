"""班级统计的公开边界。内部成员集合只用于去重与差额判断，不进入响应。"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from sqlite3 import Row

MINIMUM = 5


@dataclass(frozen=True)
class Group:
    people: frozenset[str]
    output: dict


def _release(groups: list[Group], hidden: bool) -> tuple[list[dict], bool]:
    # 绝不返回总人数、总分与隐藏项计数。若较大的分组等于同类细项的并集
    # 再加不足五人的余项，也抑制这个大组。先处理重复集合，以免重复扫描。
    distinct = {g.people for g in groups}
    suppress = set()
    for whole in distinct:
        covered = set()
        for part in distinct:
            if part < whole:
                if len(whole) - len(part) < MINIMUM:
                    suppress.add(whole)
                    break
                covered.update(part)
        if covered and 0 < len(whole) - len(covered) < MINIMUM:
            suppress.add(whole)
    return [g.output for g in groups if g.people not in suppress], hidden or bool(suppress)


def frequencies(pairs: Iterable[tuple[str, str]], combined_name: str) -> tuple[list[dict], bool]:
    buckets = defaultdict(set)
    for label, person in pairs:
        buckets[label].add(person)
    small = set()
    groups = []
    for label, contributors in buckets.items():
        if len(contributors) < MINIMUM:
            small.update(contributors)
        else:
            groups.append(Group(frozenset(contributors), {"name": label, "count": len(contributors)}))
    if len(small) >= MINIMUM:
        groups.append(Group(frozenset(small), {"name": combined_name, "count": len(small)}))
    groups.sort(key=lambda g: (-g.output["count"], g.output["name"]))
    return _release(groups, 0 < len(small) < MINIMUM)


def _mastery(point_id: str, name: str, by_person: dict[str, Fraction]) -> Group:
    mean = sum(by_person.values(), Fraction(0)) / (len(by_person) * 100)
    return Group(frozenset(by_person), {"pointId": point_id, "name": name, "mastery": float(mean)})


def point_means(rows: Iterable[Row]) -> tuple[list[dict], bool]:
    points = defaultdict(dict)
    for row in rows:
        key = (row["point_id"], row["name"], row["module_id"], row["module_title"], row["type"])
        points[key][row["learner_id"]] = Fraction(row["mastery"])
    groups = []
    small = defaultdict(lambda: defaultdict(list))
    hidden = False
    for (point, name, module, title, kind), scores in points.items():
        if len(scores) >= MINIMUM:
            groups.append(_mastery(point, name, scores))
        else:
            # 只合并同一节且同一题材类型的知识点，每名学生先求自己的平均值。
            for person, score in scores.items():
                small[(module, title, kind)][person].append(score)
    for i, ((_, title, kind), scores) in enumerate(small.items(), 1):
        if len(scores) < MINIMUM:
            hidden = True
            continue
        name = f"{title or '本课'} · {kind}（合并）"
        groups.append(
            _mastery(
                f"combined-{i}",
                name,
                {person: sum(items, Fraction(0)) / len(items) for person, items in scores.items()},
            )
        )
    return _release(groups, hidden)
