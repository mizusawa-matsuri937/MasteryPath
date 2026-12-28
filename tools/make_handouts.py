"""离线生成三份最小 PDF 解析样本，仅写入 .local/handouts。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def make_pdf(page, text):
    """用标准字体在指定页放入可检索的 ASCII 文本。"""
    ids = " ".join(f"{4 + i*2} 0 R" for i in range(page))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {page} /Kids [{ids}] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for n in range(1, page + 1):
        message = text if n == page else f"Practice handout - page {n}"
        escaped = message.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content = f"BT /F1 15 Tf 58 715 Td ({escaped}) Tj ET\n".encode("ascii")
        objects.extend([
            (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
             f"/Resources << /Font << /F1 3 0 R >> >> /Contents {3 + 2*n} 0 R >>").encode(),
            f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream",
        ])
    buf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for idx, obj in enumerate(objects, 1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode() + obj + b"\nendobj\n")
    start, count = len(buf), len(offsets) + 1
    buf.extend(f"xref\n0 {count}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        buf.extend(f"{offset:010d} 00000 n \n".encode())
    buf.extend(f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return bytes(buf)


def main():
    root = (ROOT / ".local/handouts").resolve()
    rows = json.loads((ROOT / "fixtures/m1.json").read_text(encoding="utf-8"))
    for doc in rows["documents"]:
        target = (root / doc["file"]).resolve()
        if root not in target.parents or target.suffix != ".pdf":
            raise ValueError("样例必须位于生成目录中")
        target.parent.mkdir(parents=True, exist_ok=True)
        data = make_pdf(doc["page"], doc["text"])
        try:
            with target.open("xb") as output:
                output.write(data)
        except FileExistsError:
            if target.read_bytes() != data:
                raise FileExistsError("示例目录存在同名的不同文件，请先单独保留再重试。") from None
        print(f"{target.relative_to(ROOT)} · p{doc['page']}")


if __name__ == "__main__":
    main()
