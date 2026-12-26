"""读取用户上传的材料：文本文件直接解码，PDF 提取文字。"""

from __future__ import annotations

import io
import re
import unicodedata

from pypdf import PdfReader

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 100
MAX_PAGE_STREAM_BYTES = 2 * 1024 * 1024


class ReadError(ValueError):
    """材料读不出来。信息会直接展示给用户，所以要写成看得懂的中文。"""


def normalize_cjk(text: str) -> str:
    """把 PDF 里常见的「康熙部首」还原成正常汉字。

    不少 PDF 会把「一」「入」「瓦」这类字存成外形相同的康熙部首（如 ⼀，U+2F00）。
    人眼看不出区别，但它们是另一种编码，模型和中文检测都不按正常汉字处理。
    NFKC 规范化能把它们折算回标准汉字。
    """
    return "".join(
        unicodedata.normalize("NFKC", ch) if "\u2f00" <= ch <= "\u2fdf" else ch
        for ch in text
    )


def decode_text(data: bytes) -> str:
    """文本文件解码：先按 UTF-8，失败再按 GB18030。

    Windows 记事本「另存为」出来的中文文件很多是 GBK，
    直接按 UTF-8 硬解会把中文全部丢掉。
    """
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def extract_pdf_text(data: bytes, max_chars: int | None = None) -> str:
    """提取 PDF 里的文字。

    传 max_chars 时，攒够字符就停，后面的页面不再解析——
    反正最终也只会用到前 max_chars 个字符。
    """
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        need_password = reader.is_encrypted and reader.decrypt("") == 0
    except Exception as exc:
        # 打开这一步失败的原因很多（损坏、加密算法不支持、根本不是 PDF），
        # 对用户来说是同一件事：这个文件读不了。
        raise ReadError("无法读取这个 PDF，文件可能已损坏，或者并不是 PDF。") from exc

    if need_password:
        raise ReadError("这个 PDF 设了打开密码，请先取消密码再上传。")

    parts: list[str] = []
    total = 0
    for page_index, page in enumerate(reader.pages):
        if page_index >= MAX_PDF_PAGES:
            raise ReadError(f"前 {MAX_PDF_PAGES} 页仍未读够文字，请拆分 PDF 或选择需要的章节再上传。")
        try:
            contents = page.get_contents()
            if contents is not None and len(contents.get_data()) > MAX_PAGE_STREAM_BYTES:
                raise ReadError("PDF 单页内容过大，请拆分或简化后再上传。")
            parts.append(page.extract_text() or "")
        except ReadError:
            raise
        except Exception:
            # 单页解析失败不该拖垮整份文档，跳过这一页继续
            continue
        total += len(parts[-1])
        if max_chars is not None and total >= max_chars:
            break

    text = normalize_cjk("\n".join(parts))
    if not re.search(r"[\u4e00-\u9fffA-Za-z0-9]", text):
        raise ReadError("这个 PDF 里提取不到文字，可能是扫描件或纯图片，暂时不支持这类文件。")
    return text


def read_material(uploaded, max_chars: int | None = None) -> str:
    """按文件类型读取上传的材料，读不出来时抛 ReadError。"""
    name = (getattr(uploaded, "name", "") or "").lower()
    data = uploaded.read()
    if len(data) > MAX_FILE_BYTES:
        raise ReadError("文件超过 10 MiB，请缩小或拆分后再上传。")
    if name.endswith(".pdf") or data[:5] == b"%PDF":
        return extract_pdf_text(data, max_chars)
    return decode_text(data)
