"""Fixed, public, synthetic P4–P6 inputs. No downloads and no human photographs."""

from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

QUESTIONS = (
    "就绪进程是否已具备运行条件？",
    "调度器需要给就绪进程分配什么资源？",
    "就绪进程在等待谁来分配处理器？",
    "就绪与阻塞状态的等待内容有什么不同？",
    "进程进入阻塞状态后等待什么？",
    "就绪进程是否已经在处理器上运行？",
    "如果轮转调度的时间片用完，能继续执行的进程去哪？",
    "就绪队列中的进程缺少什么运行资源？",
    "等待磁盘读取时进程处于什么状态？",
    "为什么阻塞的进程需要等待外部事件？",
    "等待磁盘读取与等待调度器分配处理器是否相同？",
    "时间片用完后进程一定进入阻塞状态吗？",
    "时间片到期且可以继续的进程会进入哪一个队列？",
    "轮转调度按什么单位分配运行机会？",
    "轮转调度下就绪进程如何依次获得运行机会？",
    "时间片过短会影响什么开销？",
    "轮转调度与上下文切换有什么关系？",
    "举例说明阻塞进程等待的外部事件。",
    "进程处于就绪状态是否还需要等磁盘读取完成？",
    "英文讲义中 scheduler 选择的任务处于什么状态？",
)


def make_images(folder: Path) -> list[dict]:
    folder.mkdir(mode=0o700)
    examples = (
        ("How many CPU slots are needed?", "tasks", "slots"),
        ("How many pages fit into memory?", "pages", "frames"),
        ("Find the shortest waiting time.", "jobs", "ticks"),
        ("Which task runs first in FCFS?", "tasks", "ticks"),
        ("Count the number of disk reads.", "pages", "reads"),
    )
    records = []
    for n in range(25):
        stem, left, right = examples[n % len(examples)]
        image = Image.new("RGB", (1100, 385), "white")
        draw = ImageDraw.Draw(image)
        draw.text((56, 46), "Operating Systems", fill="#203941", font=ImageFont.load_default(size=44))
        draw.text((56, 139), stem, fill="black", font=ImageFont.load_default(size=45))
        draw.text(
            (56, 248),
            f"Given {n + 4} {left} and {n + 1} {right}.",
            fill="black",
            font=ImageFont.load_default(size=41),
        )
        path = folder / (f"question-{n + 1:02d}" + (".jpg" if n % 2 else ".png"))
        image.save(path, quality=88)
        size = path.stat().st_size
        if not 0 < size <= 2_000_000:
            raise ValueError("不合规题图")
        records.append(
            {
                "file": path.name,
                "bytes": size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "expected": stem,
                "index": n + 1,
                "warmup": n < 5,
            }
        )
    return records
