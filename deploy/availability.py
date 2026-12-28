"""V3.3 §4.1 每分钟隔离可用性探针与短期观测窗口统计。

严格区分短期观测窗口与年度 99.0% SLA 目标：漏测分钟与超时均计入失败，
账本与汇总输出绝不记录密码、Cookie、令牌或题干/答案正文。
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

BEIJING = timezone(timedelta(hours=8))
API = "/api/v1"
ANNUAL_TARGET_PCT = 99.0
DEFAULT_TIMEOUT_SECONDS = 5.0
DEFAULT_TOPIC = "__mp_availability_probe__"
DEFAULT_POINT_NAME = "Availability Probe"
DEFAULT_DISPLAY_NAME = "Availability Probe"
PROBE_STEM = "MasteryPath availability probe check"
PROBE_ANSWER = "MP_PROBE_OK"
SCOPE_NOTICE = (
    "本统计仅反映指定短期观测窗口内的实测结果（漏测分钟与超时均计入失败），"
    "不能替代全年连续监测，严禁将短期窗口观测值宣称为达成年度 99.0% 可用率目标。"
)


class ProbeError(Exception):
    """探针配置、参数或账本解析错误。"""


@dataclass(frozen=True)
class ProbeTarget:
    username: str
    scope_id: str
    point_id: str


def now_beijing() -> datetime:
    return datetime.now(BEIJING)


def to_minute_slot(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ProbeError("时间必须包含时区信息。")
    local = moment.astimezone(BEIJING)
    return local.replace(second=0, microsecond=0)


def format_minute_slot(moment: datetime) -> str:
    return to_minute_slot(moment).strftime("%Y-%m-%dT%H:%M+08:00")


def parse_minute_slot(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ProbeError(f"无效的分钟槽时间格式：{value}") from exc
    if parsed.tzinfo is None:
        raise ProbeError(f"分钟槽时间缺少时区：{value}")
    return to_minute_slot(parsed)


def _append_ledger(ledger: Path, record: dict) -> None:
    ledger = Path(ledger)
    if ledger.is_symlink() or ledger.parent.is_symlink():
        raise ProbeError("账本路径不能为符号链接。")
    ledger.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(ledger, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _request(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    timeout: float,
    json_body: dict | None = None,
) -> httpx.Response:
    if timeout <= 0:
        raise httpx.TimeoutException("probe budget exhausted")
    kwargs: dict = {}
    # Starlette TestClient 弃用单次请求 timeout 参数；真实 httpx.Client 传递剩余时间预算。
    if type(client).__name__ != "TestClient":
        kwargs["timeout"] = max(0.001, timeout)
    if json_body is not None:
        kwargs["json"] = json_body
    return client.request(method, path, **kwargs)


def _find_isolated_target(
    client: httpx.Client,
    *,
    topic: str,
    point_name: str,
    create_if_missing: bool,
    remaining_fn: Callable[[], float],
) -> tuple[str, str]:
    listed = _request(client, "GET", f"{API}/paths", timeout=remaining_fn())
    if listed.status_code != 200:
        raise _StageError("prepare", listed.status_code, f"HTTP_{listed.status_code}")
    for path_item in listed.json().get("items", []):
        if path_item.get("topic") != topic:
            continue
        for mod in path_item.get("modules", []):
            for pt in mod.get("points", []):
                if pt.get("active"):
                    return path_item["id"], pt["id"]
        if not create_if_missing:
            raise _StageError("prepare", 404, "PROBE_POINT_MISSING")
        saved = _request(
            client,
            "PUT",
            f"{API}/paths/{path_item['id']}",
            timeout=remaining_fn(),
            json_body={
                "topic": topic,
                "goal": "Isolated availability probe scope",
                "libraryIds": path_item.get("libraryIds", []),
                "revision": path_item["revision"],
                "modules": [
                    {
                        "title": "Probe",
                        "points": [{"name": point_name, "type": "概念"}],
                    }
                ],
            },
        )
        if saved.status_code != 200:
            raise _StageError("prepare", saved.status_code, f"HTTP_{saved.status_code}")
        point_id = saved.json()["modules"][0]["points"][0]["id"]
        return path_item["id"], point_id

    if not create_if_missing:
        raise _StageError("prepare", 404, "PROBE_PATH_MISSING")
    created = _request(
        client,
        "POST",
        f"{API}/paths",
        timeout=remaining_fn(),
        json_body={"topic": topic, "goal": "Isolated availability probe scope"},
    )
    if created.status_code != 201:
        raise _StageError("prepare", created.status_code, f"HTTP_{created.status_code}")
    path_id = created.json()["id"]
    saved = _request(
        client,
        "PUT",
        f"{API}/paths/{path_id}",
        timeout=remaining_fn(),
        json_body={
            "topic": topic,
            "goal": "Isolated availability probe scope",
            "libraryIds": [],
            "revision": created.json()["revision"],
            "modules": [
                {
                    "title": "Probe",
                    "points": [{"name": point_name, "type": "概念"}],
                }
            ],
        },
    )
    if saved.status_code != 200:
        raise _StageError("prepare", saved.status_code, f"HTTP_{saved.status_code}")
    point_id = saved.json()["modules"][0]["points"][0]["id"]
    return path_id, point_id


class _StageError(Exception):
    def __init__(self, stage: str, http_status: int | None, error_code: str):
        super().__init__(error_code)
        self.stage = stage
        self.http_status = http_status
        self.error_code = error_code


def _ensure_authenticated(
    client: httpx.Client,
    *,
    username: str,
    password: str,
    display_name: str,
    allow_register: bool,
    remaining_fn: Callable[[], float],
) -> None:
    sess = _request(client, "GET", f"{API}/session", timeout=remaining_fn())
    if sess.status_code != 200:
        raise _StageError("login", sess.status_code, f"HTTP_{sess.status_code}")
    me = _request(client, "GET", f"{API}/auth/me", timeout=remaining_fn())
    if me.status_code == 200:
        account = me.json().get("account")
        if isinstance(account, dict) and account.get("username") == username:
            return
    logged = _request(
        client,
        "POST",
        f"{API}/auth/login",
        timeout=remaining_fn(),
        json_body={"username": username, "password": password},
    )
    if logged.status_code == 200:
        return
    if allow_register and logged.status_code == 401:
        reg = _request(
            client,
            "POST",
            f"{API}/auth/register",
            timeout=remaining_fn(),
            json_body={
                "username": username,
                "password": password,
                "displayName": display_name,
            },
        )
        if reg.status_code == 201:
            return
        if reg.status_code == 409:
            retry_login = _request(
                client,
                "POST",
                f"{API}/auth/login",
                timeout=remaining_fn(),
                json_body={"username": username, "password": password},
            )
            if retry_login.status_code == 200:
                return
            raise _StageError("login", retry_login.status_code, f"HTTP_{retry_login.status_code}")
        raise _StageError("login", reg.status_code, f"HTTP_{reg.status_code}")
    raise _StageError("login", logged.status_code, f"HTTP_{logged.status_code}")


def init_probe_account(
    client: httpx.Client,
    *,
    username: str,
    password: str,
    display_name: str = DEFAULT_DISPLAY_NAME,
    topic: str = DEFAULT_TOPIC,
    point_name: str = DEFAULT_POINT_NAME,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> ProbeTarget:
    """初始化或复核隔离探测账号及专属私有学习路径/知识点（绝不加入真实课程）。"""
    if timeout_seconds <= 0:
        raise ProbeError("超时上限必须大于 0 秒。")
    deadline = time.monotonic() + timeout_seconds

    def remaining() -> float:
        return deadline - time.monotonic()

    try:
        _ensure_authenticated(
            client,
            username=username,
            password=password,
            display_name=display_name,
            allow_register=True,
            remaining_fn=remaining,
        )
        scope_id, point_id = _find_isolated_target(
            client,
            topic=topic,
            point_name=point_name,
            create_if_missing=True,
            remaining_fn=remaining,
        )
    except _StageError as exc:
        raise ProbeError(f"初始化隔离探测账号失败（阶段 {exc.stage}，代码 {exc.error_code}）。") from exc
    except (httpx.HTTPError, TimeoutError) as exc:
        raise ProbeError("初始化隔离探测账号时请求失败或超时。") from exc
    return ProbeTarget(username=username, scope_id=scope_id, point_id=point_id)


def run_probe(
    client: httpx.Client,
    *,
    username: str,
    password: str,
    target: ProbeTarget | None = None,
    auto_init: bool = False,
    display_name: str = DEFAULT_DISPLAY_NAME,
    topic: str = DEFAULT_TOPIC,
    point_name: str = DEFAULT_POINT_NAME,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ledger: Path | None = None,
    now_fn: Callable[[], datetime] = now_beijing,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> tuple[dict, ProbeTarget | None]:
    """执行单次探测：查看/签发题卡 -> 提交作答 -> 读取结果并校验一致，写入脱敏账本。"""
    if timeout_seconds <= 0:
        raise ProbeError("超时上限必须大于 0 秒。")
    checked_at = now_fn().astimezone(BEIJING)
    minute_slot = format_minute_slot(checked_at)
    started = monotonic_fn()
    stage = "login"
    http_status: int | None = None
    status = "OK"
    error_code: str | None = None
    resolved_target = target

    def remaining() -> float:
        return timeout_seconds - (monotonic_fn() - started)

    try:
        _ensure_authenticated(
            client,
            username=username,
            password=password,
            display_name=display_name,
            allow_register=auto_init,
            remaining_fn=remaining,
        )
        if resolved_target is None:
            stage = "prepare"
            scope_id, point_id = _find_isolated_target(
                client,
                topic=topic,
                point_name=point_name,
                create_if_missing=auto_init,
                remaining_fn=remaining,
            )
            resolved_target = ProbeTarget(username=username, scope_id=scope_id, point_id=point_id)

        stage = "issue_card"
        issued = _request(
            client,
            "POST",
            f"{API}/paths/{resolved_target.scope_id}/cards",
            timeout=remaining(),
            json_body={
                "pointId": resolved_target.point_id,
                "kind": "SHORT",
                "stem": PROBE_STEM,
                "correctAnswer": PROBE_ANSWER,
                "explanation": "Synthetic availability probe card",
            },
        )
        http_status = issued.status_code
        if issued.status_code != 201:
            raise _StageError(stage, issued.status_code, f"HTTP_{issued.status_code}")
        attempt_id = issued.json().get("attemptId")
        if not isinstance(attempt_id, str) or not attempt_id:
            raise _StageError(stage, issued.status_code, "INVALID_CARD_RESPONSE")

        stage = "view_card"
        viewed = _request(client, "GET", f"{API}/attempts/{attempt_id}", timeout=remaining())
        http_status = viewed.status_code
        if viewed.status_code != 200:
            raise _StageError(stage, viewed.status_code, f"HTTP_{viewed.status_code}")
        viewed_body = viewed.json()
        card_body = viewed_body.get("card")
        if (
            not isinstance(card_body, dict)
            or card_body.get("attemptId") != attempt_id
            or viewed_body.get("feedback") is not None
        ):
            raise _StageError(stage, viewed.status_code, "CARD_VIEW_MISMATCH")

        stage = "submit_answer"
        submitted = _request(
            client,
            "POST",
            f"{API}/attempts/submit",
            timeout=remaining(),
            json_body={"attemptId": attempt_id, "answer": PROBE_ANSWER},
        )
        http_status = submitted.status_code
        if submitted.status_code != 200:
            raise _StageError(stage, submitted.status_code, f"HTTP_{submitted.status_code}")
        submit_body = submitted.json()
        if submit_body.get("result") != "correct" or not submit_body.get("savedAt"):
            raise _StageError(stage, submitted.status_code, "UNEXPECTED_GRADE")

        stage = "read_result"
        fetched = _request(client, "GET", f"{API}/attempts/{attempt_id}", timeout=remaining())
        http_status = fetched.status_code
        if fetched.status_code != 200:
            raise _StageError(stage, fetched.status_code, f"HTTP_{fetched.status_code}")
        stage = "verify_result"
        feedback = fetched.json().get("feedback")
        if (
            not isinstance(feedback, dict)
            or feedback.get("result") != submit_body.get("result")
            or feedback.get("savedAt") != submit_body.get("savedAt")
            or feedback.get("mastery") != submit_body.get("mastery")
        ):
            raise _StageError(stage, fetched.status_code, "RESULT_MISMATCH")
    except (httpx.TimeoutException, TimeoutError):
        status = "TIMEOUT"
        http_status = None
        error_code = "TIMEOUT"
    except _StageError as exc:
        stage = exc.stage
        http_status = exc.http_status
        status = "ERROR"
        error_code = exc.error_code
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        status = "ERROR"
        http_status = None
        error_code = "REQUEST_ERROR"

    elapsed_ms = round(max(0.0, (monotonic_fn() - started) * 1000.0), 2)
    if status == "OK" and elapsed_ms > timeout_seconds * 1000.0:
        status = "TIMEOUT"
        error_code = "TIMEOUT"

    record = {
        "minuteSlot": minute_slot,
        "checkedAt": checked_at.isoformat(timespec="seconds"),
        "status": status,
        "latencyMs": elapsed_ms,
        "httpStatus": http_status,
        "stage": stage,
        "timeoutSeconds": timeout_seconds,
        "errorCode": error_code,
    }
    if ledger is not None:
        _append_ledger(ledger, record)
    return record, resolved_target


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[index]


def summarize(
    ledger: Path,
    *,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """按北京时间逐分钟核对账本，将漏测与超时/报错全部计入失败，强制区分短期与年度口径。"""
    ledger_path = Path(ledger)
    if ledger_path.is_symlink() or not ledger_path.is_file():
        raise ProbeError("账本文件不存在或不是普通文件。")

    entries: list[tuple[datetime, dict]] = []
    for lineno, raw in enumerate(ledger_path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ProbeError(f"账本第 {lineno} 行 JSON 解析失败。") from exc
        if not isinstance(item, dict) or "minuteSlot" not in item or "status" not in item:
            raise ProbeError(f"账本第 {lineno} 行缺少必填字段。")
        slot = parse_minute_slot(str(item["minuteSlot"]))
        entries.append((slot, item))

    if start is not None:
        window_start = parse_minute_slot(start)
    elif entries:
        window_start = min(slot for slot, _ in entries)
    else:
        window_start = None

    if end is not None:
        window_end = parse_minute_slot(end)
    elif entries:
        window_end = max(slot for slot, _ in entries)
    else:
        window_end = None

    if window_start is None or window_end is None:
        return {
            "windowStart": None,
            "windowEnd": None,
            "observedMinutes": 0,
            "probeCount": 0,
            "succeededMinutes": 0,
            "failedMinutes": 0,
            "missedMinutes": 0,
            "timeoutMinutes": 0,
            "errorMinutes": 0,
            "observedAvailabilityPct": None,
            "maxLatencyMs": None,
            "p95LatencyMs": None,
            "annualTargetPct": ANNUAL_TARGET_PCT,
            "certifiesAnnualTarget": False,
            "scopeNotice": SCOPE_NOTICE,
        }

    if window_start > window_end:
        raise ProbeError("观测结束分钟不得早于开始分钟。")

    # 同一分钟槽只要存在任意失败记录即判该槽失败，防止重复补测掩盖故障。
    slot_statuses: dict[datetime, str] = {}
    latencies: list[float] = []
    probe_count = 0
    for slot, item in entries:
        if slot < window_start or slot > window_end:
            continue
        probe_count += 1
        latency = item.get("latencyMs")
        if isinstance(latency, (int, float)) and not isinstance(latency, bool):
            latencies.append(float(latency))
        current = str(item.get("status", "ERROR")).upper()
        previous = slot_statuses.get(slot)
        if previous is None:
            slot_statuses[slot] = current if current in ("OK", "TIMEOUT", "ERROR") else "ERROR"
        elif current == "TIMEOUT" or previous == "TIMEOUT":
            slot_statuses[slot] = "TIMEOUT"
        elif current != "OK" or previous != "OK":
            slot_statuses[slot] = "ERROR"

    total_minutes = int((window_end - window_start).total_seconds() // 60) + 1
    succeeded = 0
    missed = 0
    timed_out = 0
    errored = 0
    cursor = window_start
    step = timedelta(minutes=1)
    for _ in range(total_minutes):
        state = slot_statuses.get(cursor)
        if state is None:
            missed += 1
        elif state == "OK":
            succeeded += 1
        elif state == "TIMEOUT":
            timed_out += 1
        else:
            errored += 1
        cursor += step

    failed = missed + timed_out + errored
    availability_pct = round((succeeded / total_minutes) * 100.0, 4)
    return {
        "windowStart": format_minute_slot(window_start),
        "windowEnd": format_minute_slot(window_end),
        "observedMinutes": total_minutes,
        "probeCount": probe_count,
        "succeededMinutes": succeeded,
        "failedMinutes": failed,
        "missedMinutes": missed,
        "timeoutMinutes": timed_out,
        "errorMinutes": errored,
        "observedAvailabilityPct": availability_pct,
        "maxLatencyMs": round(max(latencies), 2) if latencies else None,
        "p95LatencyMs": round(_p95(latencies), 2) if latencies else None,
        "annualTargetPct": ANNUAL_TARGET_PCT,
        "certifiesAnnualTarget": False,
        "scopeNotice": SCOPE_NOTICE,
    }


def run_window(
    client: httpx.Client,
    *,
    username: str,
    password: str,
    ledger: Path,
    minutes: int,
    interval_seconds: float = 60.0,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    auto_init: bool = False,
    topic: str = DEFAULT_TOPIC,
    point_name: str = DEFAULT_POINT_NAME,
    now_fn: Callable[[], datetime] = now_beijing,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict:
    """在隔离环境连续执行指定轮数探测并输出汇总（支持测试注入可控时钟与间隔）。"""
    if minutes < 1:
        raise ProbeError("观测轮数必须为正整数。")
    if interval_seconds < 0:
        raise ProbeError("轮次间隔不能为负数。")
    target: ProbeTarget | None = None
    records: list[dict] = []
    for index in range(minutes):
        round_started = monotonic_fn()
        record, target = run_probe(
            client,
            username=username,
            password=password,
            target=target,
            auto_init=auto_init,
            topic=topic,
            point_name=point_name,
            timeout_seconds=timeout_seconds,
            ledger=ledger,
            now_fn=now_fn,
            monotonic_fn=monotonic_fn,
        )
        records.append(record)
        if index + 1 < minutes and interval_seconds > 0:
            elapsed = max(0.0, monotonic_fn() - round_started)
            sleep_for = max(0.0, interval_seconds - elapsed)
            if sleep_for > 0:
                sleeper(sleep_for)
    start_slot = records[0]["minuteSlot"]
    end_slot = records[-1]["minuteSlot"]
    return {
        "completedRounds": len(records),
        "summary": summarize(ledger, start=start_slot, end=end_slot),
    }


def _read_password(password_stdin: bool) -> str:
    if password_stdin:
        value = sys.stdin.readline(132).rstrip("\r\n")
    else:
        value = os.getenv("MP_PROBE_PASSWORD", "")
    if not value:
        raise ProbeError("缺少探测账号密码，请通过受保护环境文件提供 MP_PROBE_PASSWORD 或使用 --password-stdin。")
    return value


def _build_client(base_url: str, *, insecure: bool) -> httpx.Client:
    return httpx.Client(
        base_url=base_url.rstrip("/"),
        verify=not insecure,
        follow_redirects=False,
        trust_env=False,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    def add_connection_args(cmd: argparse.ArgumentParser) -> None:
        cmd.add_argument(
            "--base-url",
            default=os.getenv("MP_PROBE_BASE_URL", "http://127.0.0.1:8000"),
            help="目标服务基址，默认读取 MP_PROBE_BASE_URL 或 http://127.0.0.1:8000",
        )
        cmd.add_argument(
            "--username",
            default=os.getenv("MP_PROBE_USERNAME", "mp_availability_probe"),
            help="隔离探测账号名，默认读取 MP_PROBE_USERNAME",
        )
        cmd.add_argument(
            "--password-stdin",
            action="store_true",
            help="从标准输入读取一行探测密码（否则读取环境变量 MP_PROBE_PASSWORD）",
        )
        cmd.add_argument("--topic", default=os.getenv("MP_PROBE_TOPIC", DEFAULT_TOPIC))
        cmd.add_argument("--point-name", default=os.getenv("MP_PROBE_POINT", DEFAULT_POINT_NAME))
        cmd.add_argument(
            "--timeout",
            type=float,
            default=float(os.getenv("MP_PROBE_TIMEOUT", str(DEFAULT_TIMEOUT_SECONDS))),
            help="单次探测总超时上限（秒），默认 5.0",
        )
        cmd.add_argument(
            "--insecure",
            action="store_true",
            help="仅限本机自签证书演练时跳过 TLS 证书链校验，生产环境禁止启用",
        )

    init_cmd = sub.add_parser("init-probe-account", help="初始化或复核隔离探测账号及专属私有路径")
    add_connection_args(init_cmd)
    init_cmd.add_argument("--display-name", default=DEFAULT_DISPLAY_NAME)

    probe_cmd = sub.add_parser("probe", help="执行一次可用性探测并写入 JSONL 账本")
    add_connection_args(probe_cmd)
    probe_cmd.add_argument(
        "--ledger",
        type=Path,
        default=Path(os.getenv("MP_PROBE_LEDGER", ".local/availability-probe.jsonl")),
    )
    probe_cmd.add_argument("--auto-init", action="store_true", help="隔离账号或路径不存在时自动初始化")

    run_cmd = sub.add_parser("run", help="连续执行指定轮数探测并输出窗口摘要")
    add_connection_args(run_cmd)
    run_cmd.add_argument(
        "--ledger",
        type=Path,
        default=Path(os.getenv("MP_PROBE_LEDGER", ".local/availability-probe.jsonl")),
    )
    run_cmd.add_argument("--minutes", type=int, default=5, help="探测轮数，默认 5")
    run_cmd.add_argument(
        "--interval-seconds",
        type=float,
        default=60.0,
        help="相邻两轮间隔秒数，默认 60.0（测试时可设较小值）",
    )
    run_cmd.add_argument("--auto-init", action="store_true", help="隔离账号或路径不存在时自动初始化")

    sum_cmd = sub.add_parser("summarize", help="按分钟逐槽统计账本（漏测与超时均计失败）")
    sum_cmd.add_argument(
        "--ledger",
        type=Path,
        default=Path(os.getenv("MP_PROBE_LEDGER", ".local/availability-probe.jsonl")),
    )
    sum_cmd.add_argument("--start", default=None, help="起始分钟槽，如 2026-12-28T10:00+08:00")
    sum_cmd.add_argument("--end", default=None, help="结束分钟槽，如 2026-12-28T10:59+08:00")

    args = parser.parse_args()
    try:
        if args.action == "summarize":
            result = summarize(args.ledger, start=args.start, end=args.end)
        elif args.action == "init-probe-account":
            password = _read_password(args.password_stdin)
            with _build_client(args.base_url, insecure=args.insecure) as client:
                target = init_probe_account(
                    client,
                    username=args.username,
                    password=password,
                    display_name=args.display_name,
                    topic=args.topic,
                    point_name=args.point_name,
                    timeout_seconds=args.timeout,
                )
            result = {
                "username": target.username,
                "scopeId": target.scope_id,
                "pointId": target.point_id,
                "isolated": True,
            }
        elif args.action == "probe":
            password = _read_password(args.password_stdin)
            with _build_client(args.base_url, insecure=args.insecure) as client:
                record, _ = run_probe(
                    client,
                    username=args.username,
                    password=password,
                    auto_init=args.auto_init,
                    topic=args.topic,
                    point_name=args.point_name,
                    timeout_seconds=args.timeout,
                    ledger=args.ledger,
                )
            result = record
        else:
            password = _read_password(args.password_stdin)
            with _build_client(args.base_url, insecure=args.insecure) as client:
                result = run_window(
                    client,
                    username=args.username,
                    password=password,
                    ledger=args.ledger,
                    minutes=args.minutes,
                    interval_seconds=args.interval_seconds,
                    timeout_seconds=args.timeout,
                    auto_init=args.auto_init,
                    topic=args.topic,
                    point_name=args.point_name,
                )
    except (ProbeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
