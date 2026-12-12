"""测试用的辅助工具：现场生成最简单的 PDF，以及模仿上传文件的对象。"""

from __future__ import annotations


def make_pdf(pages: list[list[str]]) -> bytes:
    """生成一个最简单的 PDF（Helvetica 字体、纯 ASCII 文本），只用来测提取逻辑。"""

    def escape(line: str) -> str:
        return line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}

    def add_object(number: int, body: bytes) -> None:
        offsets[number] = len(out)
        out.extend(f"{number} 0 obj\n".encode())
        out.extend(body)
        out.extend(b"\nendobj\n")

    page_ids = [4 + 2 * i for i in range(len(pages))]
    add_object(1, b"<< /Type /Catalog /Pages 2 0 R >>")
    add_object(
        2,
        f"<< /Type /Pages /Kids [{' '.join(f'{i} 0 R' for i in page_ids)}] /Count {len(pages)} >>".encode(),
    )
    add_object(3, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for i, lines in enumerate(pages):
        page_id, content_id = 4 + 2 * i, 5 + 2 * i
        add_object(
            page_id,
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode(),
        )
        commands = ["BT", "/F1 12 Tf", "72 720 Td"]
        for j, line in enumerate(lines):
            if j:
                commands.append("0 -16 Td")
            commands.append(f"({escape(line)}) Tj")
        commands.append("ET")
        stream = "\n".join(commands).encode("ascii")
        add_object(
            content_id, f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )

    xref_pos = len(out)
    count = 4 + 2 * len(pages)
    out.extend(f"xref\n0 {count}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for number in range(1, count):
        out.extend(f"{offsets[number]:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(out)


class FakeUpload:
    """模仿 Streamlit 的上传文件对象：有 name，能 read()。"""

    def __init__(self, name: str, data: bytes) -> None:
        self.name = name
        self._data = data

    def read(self) -> bytes:
        return self._data
