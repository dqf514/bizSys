"""上传文件**分块**读取工具（避免「先整份读进内存再校验大小」）。

背景（P2-安全）：全仓上传端点此前一律 `file.file.read()` —— 把**整个文件**读进内存，
之后才比对 `settings.upload_max_mb`（默认 50MB）。也就是说：

- 攻击者只要声明一个 50MB 的 multipart，每个请求就让进程先分配 50MB；
- 并发几个上传就能把 worker 打到 OOM（50MB × N）；
- 知识库批量上传（`knowledge/router.py`）更是**同时持有多份**；
- 超限文件的内容已经完整进过内存，校验只是「事后拒绝」，没有省下任何开销。

这里改成 **64KB 分块 + 累计字节数超限立即中断**：内存峰值恒定 64KB，超限文件在
第一块之后就被拒（请求体仍会被 Starlette 读完并丢弃，但不会被我们复制进堆）。

用法::

    from app.core.upload import read_upload_limited, max_upload_bytes

    data = read_upload_limited(file, max_upload_bytes())            # 抛 GENERIC_PARAM
    data = read_upload_limited(file, 2 * 1024 * 1024, code=R.KNOWLEDGE_FILE_TOO_LARGE)
    data = await read_upload_limited_async(file, max_upload_bytes())  # await file.read()

两个入口返回的都是 `bytes`（与旧口径一致），调用方无需改动。
"""

from __future__ import annotations

from typing import Any

from app.core import response as R
from app.core.config import settings
from app.core.exceptions import BizException

#: 单块大小。64KB 在「系统调用开销」与「内存峰值」之间取平衡。
CHUNK_SIZE = 64 * 1024


def max_upload_bytes(mb: int | None = None) -> int:
    """上传大小上限（字节）。默认取 `settings.upload_max_mb`。"""
    return int(mb if mb is not None else settings.upload_max_mb) * 1024 * 1024


def _too_large(max_bytes: int, code: int, message: str) -> BizException:
    mb = max(1, round(max_bytes / 1024 / 1024))
    return BizException(code, message or f"文件超过允许的大小上限（{mb}MB）")


def read_upload_limited(
    file: Any,
    max_bytes: int,
    *,
    code: int = R.GENERIC_PARAM,
    message: str = "",
) -> bytes:
    """同步分块读取（对应 `file.file.read()` 的调用点）。

    `file` 传 `UploadFile`（取其 `.file`）或直接传文件对象均可。
    累计超过 `max_bytes` **立即中断**并抛 `BizException(code)`。
    """
    fh = getattr(file, "file", file)
    if max_bytes <= 0:
        return fh.read()
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = fh.read(CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise _too_large(max_bytes, code, message)
        chunks.append(chunk)
    return b"".join(chunks)


async def read_upload_limited_async(
    file: Any,
    max_bytes: int,
    *,
    code: int = R.GENERIC_PARAM,
    message: str = "",
) -> bytes:
    """异步分块读取（对应 `await file.read()` 的调用点）。"""
    if max_bytes <= 0:
        return await file.read()
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise _too_large(max_bytes, code, message)
        chunks.append(chunk)
    return b"".join(chunks)


__all__ = [
    "CHUNK_SIZE",
    "max_upload_bytes",
    "read_upload_limited",
    "read_upload_limited_async",
]
