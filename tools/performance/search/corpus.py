"""固定的双语操作系统练习。每卷 50 个自然段，默认 800/80 也恰好切成 50 段。"""

from hashlib import sha256

FULL_SIZE = 10_000
PARAGRAPHS = 50
STRIDE = 720
CASES = (
    ("时间片轮转", "时间片轮转中用完配额后怎样排队？", "用完配额仍未完成的任务排到就绪队尾。"),
    ("最短作业优先", "最短作业优先会让哪类工作等待更久？", "短任务持续到达时，长任务可能饥饿。"),
    (
        "多级反馈队列",
        "多级反馈队列如何区分不同任务？",
        "根据运行行为调整优先级，交互任务通常较早获得响应。",
    ),
    ("上下文切换", "上下文切换要保存什么状态？", "保存寄存器和程序计数器，随后恢复另一任务的状态。"),
    ("优先级反转", "优先级反转为何会拖慢关键任务？", "持锁的低优先级任务被抢占，高优先级任务因此等待。"),
    ("信号量", "信号量怎样控制资源数量？", "成功申请消耗一个许可，归还时释放一个许可。"),
    ("互斥锁", "互斥锁能保护哪一段代码？", "同一时刻只允许一个持有者进入受保护的临界区。"),
    ("条件变量", "条件变量被唤醒后为何仍需检查？", "重新获得锁时，共享条件可能已经改变。"),
    ("读写锁", "读写锁允许哪些操作并行？", "多个读者可以共享访问，写者需要独占。"),
    ("银行家算法", "银行家算法在授予请求前验证什么？", "模拟分配，确认系统仍存在安全执行序列。"),
    ("死锁预防", "死锁预防为什么能用统一加锁次序？", "所有参与者按相同顺序申请资源可破坏循环等待。"),
    ("缺页中断", "缺页中断怎样恢复合法访问？", "调入对应页面，更新映射，重新执行出错指令。"),
    ("写时复制", "写时复制何时才分配独立副本？", "开始共享只读数据，某方首次修改时才复制。"),
    ("地址转换", "地址转换如何得到物理位置？", "用虚拟页号查找页框，再拼接页内偏移。"),
    ("快表", "快表为什么能减少访存次数？", "缓存近期映射，命中时可省去查页表的开销。"),
    ("工作集", "工作集描述哪个时间范围的访问？", "它记录最近一个窗口内用到的不同页面。"),
    ("内存抖动", "内存抖动时处理器为何利用率低？", "可用页框不足导致频繁换页，实际计算时间下降。"),
    ("伙伴系统", "伙伴系统怎样合并空闲块？", "相邻且互为伙伴的同阶空闲块可以合并成更大块。"),
    ("外部碎片", "外部碎片为何会导致连续分配失败？", "空间总量足够，但被分散成多个小区域。"),
    ("直接内存访问", "直接内存访问由谁搬运数据？", "控制器负责在设备和主存之间传输数据。"),
    ("中断向量", "中断向量指向什么位置？", "该表项提供对应处理程序的入口信息。"),
    ("磁盘寻道", "磁盘寻道时间与什么运动有关？", "机械磁头移动到目标磁道所需的时间。"),
    ("索引节点", "索引节点记录了哪些文件信息？", "记录文件元数据和定位数据块所需的信息。"),
    ("硬链接", "硬链接与原来的目录项共享什么？", "同一文件系统中的多个目录项指向相同文件实体。"),
    ("符号链接", "符号链接为何可能失效？", "保存的是目标路径，目标移动后路径可能不再有效。"),
    ("日志文件系统", "日志文件系统怎样协助崩溃恢复？", "先记录修改意图，重启时据此重放已提交的变更。"),
    ("管道通信", "管道通信如何实现单向传递？", "数据写入一端，并从另一端按顺序读取。"),
    ("共享内存", "共享内存为何还需要同步？", "多个参与者可以并发修改同一块数据，必须协调访问。"),
    ("系统调用", "系统调用如何进入内核？", "用户程序通过受控入口请求特权服务。"),
    ("虚拟机监控器", "虚拟机监控器怎样隔离来宾？", "为不同来宾管理独立的资源视图并控制特权操作。"),
)

_TASKS = (
    "Compare the two traces and explain why the second event occurs earlier.",
    "Reverse the input order and predict how the final observation changes.",
    "Keep the initial state fixed and identify the first divergent decision.",
    "Vary the arrival rate while holding the other parameters constant.",
    "Give a counterexample to a rule inferred from the first run alone.",
)
_GUIDE = (
    "Begin by listing the initial conditions in a table. Mark every transition on a time line and "
    "write down which requests are still outstanding. Distinguish an observation at one instant from "
    "a total over the entire interval. Check the units before comparing the two runs. "
    "When two events coincide, apply the stated tie rule and note the alternative outcome. "
    "Draw a second diagram for the boundary case. Explain which assumption matters, then test "
    "that assumption on a separate trace. Report both the calculation and the reasoning. "
)


def source(number: int) -> bytes:
    topic, _, answer = CASES[(number - 1) % len(CASES)]
    rows = []
    for i in range(1, PARAGRAPHS + 1):
        start = (number * 37 + i * 13) % 997
        delay = 1 + (number * 17 + i * 7) % 113
        text = (
            f"练习卷 p3vol{number:05d} 第 {i:02d} 节。{topic}。{answer} "
            f"Trace A begins at {start} ms, trace B at {start + delay} ms, "
            f"with {1 + i % 8} workers and {number % 19 + 2} units per worker. "
            f"{_TASKS[i % len(_TASKS)]} {_GUIDE}"
        )
        # 不在句中截断。每节用定宽的分隔线结束，节间保留一个空行。
        cutoff = text.rfind(".", 0, STRIDE - 4) + 1
        rows.append((text[:cutoff] + "\n").ljust(STRIDE - 2, "-"))
    return "\n\n".join(rows).encode()


def samples(count: int) -> list[int]:
    """跨越整库，包括首尾，共 30 个不同原件。"""
    if count < len(CASES):
        raise ValueError("至少需要 30 份独立原件")
    return [1 + i * (count - 1) // (len(CASES) - 1) for i in range(len(CASES))]


def question_digest() -> str:
    return sha256("\n".join(question for _, question, _ in CASES).encode()).hexdigest()
