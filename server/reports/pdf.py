"""个人报告使用进程内画布。数据只来自已验权的统计结果，不生成服务器临时文档。"""

import os
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.pdfgen.canvas import Canvas

WIDTH, HEIGHT = A4
LEFT, RIGHT = 42, WIDTH - 42
BOTTOM = 68
INK = "#162F2C"
MUTED = "#526C66"
GREEN = "#086B58"
LINE = "#D7E4DF"
PALE = "#EEF6F2"
_register = Lock()


@lru_cache(maxsize=1)
def _font() -> str:
    # 已安装的 TrueType 按实际字形嵌入子集，不下载字体，也不在仓库分发字体文件。
    configured = os.getenv("MP_REPORT_FONT")
    choices = [
        ("/System/Library/Fonts/STHeiti Light.ttc", 1),
        ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
        ("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", 0),
        ("C:/Windows/Fonts/msyh.ttc", 0),
        ("C:/Windows/Fonts/simsun.ttc", 0),
    ]
    if configured:
        choices.insert(0, (configured, 0))
    with _register:
        for name, index in choices:
            if not Path(name).is_file():
                continue
            try:
                face = TTFont("MP-Report", name, subfontIndex=index)
            except (TTFError, ValueError, OSError, IndexError):
                continue
            if all(ord(char) in face.face.charWidths for char in "个人学情报告"):
                pdfmetrics.registerFont(face)
                return "MP-Report"
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        return "STSong-Light"


def percent(value: float) -> str:
    return f"{value * 100:.2f}".rstrip("0").rstrip(".") + "%"


class Document:
    def __init__(self, report: dict):
        self.data = report
        self.font = _font()
        self.output = BytesIO()
        self.canvas = Canvas(self.output, pagesize=A4, pageCompression=1)
        self.canvas.setTitle("个人学情报告")
        self.canvas.setAuthor("MasteryPath")
        self._header()

    def _text(self, x, y, text, size=10, color=INK, *, right=False, font=None):
        c = self.canvas
        c.setFillColor(HexColor(color))
        c.setFont(font or self.font, size)
        (c.drawRightString if right else c.drawString)(x, y, text)

    def _line(self, x1, y1, x2, y2):
        self.canvas.setStrokeColor(HexColor(LINE))
        self.canvas.setLineWidth(0.65)
        self.canvas.line(x1, y1, x2, y2)

    def _wrap(self, text, width, size):
        line = ""
        for char in " ".join(text.split()):
            if line and pdfmetrics.stringWidth(line + char, self.font, size) > width:
                yield line
                line = ""
            line += char
        yield line

    def _header(self):
        c = self.canvas
        y = HEIGHT - 47
        c.setFillColor(HexColor(GREEN))
        c.roundRect(LEFT, y - 4, 20, 20, 4, stroke=0, fill=1)
        c.setLineWidth(1.45)
        c.setStrokeColor(HexColor("#FFFFFF"))
        c.lines(
            [
                (LEFT + 4, y, LEFT + 7, y + 10),
                (LEFT + 7, y + 10, LEFT + 11, y + 4),
                (LEFT + 11, y + 4, LEFT + 14, y + 9),
                (LEFT + 14, y + 9, LEFT + 16, y),
            ]
        )
        self._text(LEFT + 27, y + 1, "MasteryPath", 13, GREEN, font="Helvetica-Bold")
        self._text(
            RIGHT,
            y + 1,
            f"{self.data['start']} 至 {self.data['end']}  ·  北京时间",
            9,
            MUTED,
            right=True,
        )
        self._line(LEFT, y - 19, RIGHT, y - 19)
        self.y = y - 50

    def _footer(self):
        self._line(LEFT, 50, RIGHT, 50)
        self._text(LEFT, 31, "个人学习记录  ·  仅供本人查阅", 9, MUTED)
        self._text(RIGHT, 31, f"第 {self.canvas.getPageNumber()} 页", 9, MUTED, right=True)

    def _space(self, required):
        if self.y - required >= BOTTOM:
            return False
        self._footer()
        self.canvas.showPage()
        self._header()
        return True

    def _overview(self):
        self._text(LEFT, self.y - 5, "个人学情报告", 23)
        self.y -= 31
        scope = self.data["scope"]
        kind = "个人路径" if scope["kind"] == "PATH" else "教学班"
        for line in self._wrap(f"{kind}  /  " + scope["name"], RIGHT - LEFT, 11):
            self._text(LEFT, self.y, line, 11, MUTED)
            self.y -= 16
        self.y -= 8
        if self.data["status"] == "EMPTY":
            self._text(LEFT, self.y - 43, "暂无数据", 16, GREEN)
            self._text(LEFT, self.y - 69, "所选范围截至期末没有可展示的统计记录。", 11, MUTED)
            self.y -= 98
            return
        review = self.data["reviews"]
        values = [
            ("期内有效作答", str(self.data["gradedCount"]), "次"),
            ("连续学习", str(self.data["streakDays"]), "天"),
            (
                "复习完成率",
                percent(review["rate"]) if review["rate"] is not None else "无到期任务",
                f"已完成 {review['completed']} / {review['due']} 轮" if review["due"] else "",
            ),
        ]
        top = self.y
        self.canvas.setFillColor(HexColor(PALE))
        self.canvas.roundRect(LEFT, top - 78, RIGHT - LEFT, 78, 6, stroke=0, fill=1)
        for i, (label, value, note) in enumerate(values):
            x = LEFT + [16, 174, 315][i]
            if i:
                self._line(x - 16, top - 15, x - 16, top - 63)
            self._text(x, top - 23, label, 10, MUTED)
            size = 18 if i < 2 else 15
            self._text(x, top - 54, value, size, GREEN)
            extent = pdfmetrics.stringWidth(value, self.font, size)
            if i == 2 and extent + pdfmetrics.stringWidth(note, self.font, 9) > 158:
                self._text(x, top - 69, note, 8, MUTED)
            else:
                self._text(x + extent + 7, top - 54, note, 9, MUTED)
        self.y = top - 103

    def _section(self, title, secondary):
        self._text(LEFT, self.y, title, 13)
        self._text(RIGHT, self.y, secondary, 9, MUTED, right=True)
        self._line(LEFT, self.y - 11, RIGHT, self.y - 11)
        self.y -= 11

    def _row(self, text, value, secondary=None):
        pieces = list(self._wrap(text, 255 if secondary is not None else RIGHT - LEFT - 125, 10.2))
        height = max(32, 16 + len(pieces) * 15)
        if self._space(height):
            self._section(
                "期末掌握度（续）" if secondary is not None else "错因分布（续）",
                "掌握度   /   判定" if secondary is not None else "确认条目数",
            )
        y = self.y - 20
        for i, line in enumerate(pieces):
            self._text(LEFT, y - i * 15, line, 10.2)
        if secondary is not None:
            self.canvas.setFillColor(HexColor(LINE))
            self.canvas.roundRect(322, y + 1, 103, 6, 3, stroke=0, fill=1)
            if value > 0:
                self.canvas.setFillColor(HexColor(GREEN))
                self.canvas.roundRect(
                    322, y + 1, 103 * value, 6, min(3, 103 * value / 2), stroke=0, fill=1
                )
            self._text(476, y, percent(value), 10, INK, right=True)
            self._text(
                RIGHT,
                y,
                "已掌握" if secondary else "学习中",
                10,
                GREEN if secondary else MUTED,
                right=True,
            )
        else:
            self._text(RIGHT, y, str(value), 10, INK, right=True)
        self.y -= height
        self._line(LEFT, self.y, RIGHT, self.y)

    def _details(self):
        if self.data["status"] == "EMPTY":
            return
        self._section("期末掌握度", "掌握度   /   判定")
        for point in self.data["points"]:
            self._row(point["name"], point["mastery"], point["mastered"])
        if not self.data["points"]:
            self._text(LEFT, self.y - 21, "暂无有效判分记录", 10, MUTED)
            self.y -= 32
        self.y -= 28
        self._space(56)
        self._section("错因分布", "确认条目数")
        for cause in self.data["causes"]:
            self._row(cause["name"], cause["count"])
        if not self.data["causes"]:
            self._text(LEFT, self.y - 21, "本期没有已确认的错题", 10, MUTED)
            self.y -= 32

    def render(self) -> bytes:
        self._overview()
        self._details()
        self.y -= 27
        self._space(65)
        self._text(LEFT, self.y, "统计口径", 10, GREEN)
        for line in (
            "掌握度与判定沿用截至期末最近一次有效作答的快照。连续学习从期末逐日向前回溯。",
            "复习按期内首次到期轮次计算，答错也算完成。错因按确认时间纳入，读取期末修订。",
        ):
            self.y -= 17
            self._text(LEFT, self.y, line, 9, MUTED)
        self._footer()
        self.canvas.save()
        return self.output.getvalue()


def render_personal(report: dict) -> bytes:
    return Document(report).render()
