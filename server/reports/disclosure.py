"""班级统计的公开边界。内部成员集合只用于去重与差额判断，不进入响应。"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from sqlite3 import Row

MINIMUM = 5


@dataclass(frozen=True)
class Group:
    people: frozenset[str]
    output: dict


def _reveals_remainder(whole: frozenset[str], groups: set[frozenset[str]]) -> bool:
    """任意若干可见子组并集从大组扣除，是否能孤立 1 至 4 人。"""
    parts = [group for group in groups if group < whole]
    if not parts:
        return False
    if any(len(whole) - len(part) < MINIMUM for part in parts):
        return True
    # 对于希望留下的学生 x，最小非空余项可从大组扣除所有不含 x 的子组得到。
    # 此时剩余的 y 恰好满足 y 参加的所有子组也包含 x。用位集替代枚举子组组合。
    masks = dict.fromkeys(whole, 0)
    for bit, part in enumerate(parts):
        flag = 1 << bit
        for student in part:
            masks[student] |= flag
    signatures = Counter(masks.values())
    for target, frequency in signatures.items():
        if frequency >= MINIMUM:
            continue
        left = 0
        for mask, n in signatures.items():
            if (mask & target) == mask:
                left += n
                if left >= MINIMUM:
                    break
        if left < MINIMUM:
            return True
    return False


def _release(groups: list[Group], hidden: bool) -> tuple[list[dict], bool]:
    distinct = {g.people for g in groups}
    suppress = {whole for whole in distinct if _reveals_remainder(whole, distinct)}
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
