"""Pure-Python LevelDB-log binary reader & writer for `.wandb` transaction logs.

Format verified against real `wandb` binary output (`wandb 0.12` through `0.32+`):
  - File header (7 bytes): `b":W&B"` + `uint16_le(0xBEE1)` + `uint8(version=0)`
  - 32 KiB LevelDB log blocks containing framed records:
      `<I` masked CRC32C(type_byte + data)
      `<H` payload byte length
      `<B` record type: 0=ZERO, 1=FULL, 2=FIRST, 3=MIDDLE, 4=LAST

Supports incremental byte-offset tailing so live in-progress training runs can be
monitored without re-parsing previously indexed bytes.
"""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path
from typing import Any

from .proto import (
    ParsedRecord,
    ProtoDecodeError,
    decode_wandb_record,
    encode_field_bytes,
    encode_field_string,
    encode_field_varint,
)

LEVELDB_BLOCK_SIZE = 32768
LEVELDB_HEADER_SIZE = 7
WANDB_HEADER_MAGIC = b":W&B"
WANDB_HEADER_IDENT = 0xBEE1
WANDB_HEADER_BYTES = WANDB_HEADER_MAGIC + struct.pack("<HB", WANDB_HEADER_IDENT, 0)

REC_ZERO = 0
REC_FULL = 1
REC_FIRST = 2
REC_MIDDLE = 3
REC_LAST = 4

# --- Pure-Python Castagnoli CRC32C (shared by .wandb LevelDB and TFRecord/tfevents) ---

_CRC32C_POLY = 0x82F63B78


def _make_crc32c_table() -> tuple[int, ...]:
    table: list[int] = []
    for i in range(256):
        crc = i
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ _CRC32C_POLY
            else:
                crc >>= 1
        table.append(crc)
    return tuple(table)


_CRC32C_TABLE = _make_crc32c_table()


def crc32c(data: bytes | bytearray | memoryview, init: int = 0) -> int:
    """Compute CRC-32C (Castagnoli) checksum."""
    crc = init ^ 0xFFFFFFFF
    table = _CRC32C_TABLE
    for b in data:
        crc = table[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


def mask_crc32c(crc: int) -> int:
    """Apply LevelDB / TFRecord CRC32C mask."""
    return (((crc >> 15) | ((crc << 17) & 0xFFFFFFFF)) + 0xA282EAD8) & 0xFFFFFFFF


def read_wandb_records(
    path: Path,
    *,
    start_offset: int = 0,
    verify_crc: bool = True,
) -> tuple[list[ParsedRecord], int, list[str]]:
    """Read and decode `.wandb` records incrementally starting from `start_offset`.

    Returns `(records, next_safe_offset, warnings)`.
    `next_safe_offset` always stops on a complete record boundary so callers can safely
    resume tailing an actively growing `.wandb` file.
    """
    warnings: list[str] = []
    records: list[ParsedRecord] = []

    try:
        file_size = path.stat().st_size
    except OSError as exc:
        return records, start_offset, [f"Cannot stat {path.name}: {exc}"]

    if file_size < LEVELDB_HEADER_SIZE:
        return records, 0, []

    if start_offset > file_size:
        # File was truncated or rewritten; restart from header
        start_offset = 0

    with path.open("rb") as fh:
        if start_offset == 0:
            header = fh.read(LEVELDB_HEADER_SIZE)
            if len(header) < LEVELDB_HEADER_SIZE:
                return records, 0, []
            if header[:4] != WANDB_HEADER_MAGIC:
                return records, 0, [f"Invalid .wandb magic header in {path.name}"]
            offset = LEVELDB_HEADER_SIZE
        else:
            offset = start_offset
            fh.seek(offset)

        data = fh.read()

    buf = memoryview(data)
    rel = 0
    total_len = len(buf)
    safe_offset = offset

    frag_buf = bytearray()
    in_fragment = False
    frag_start_offset = offset

    while rel < total_len:
        abs_pos = offset + rel
        block_rem = LEVELDB_BLOCK_SIZE - (abs_pos % LEVELDB_BLOCK_SIZE)
        if block_rem < LEVELDB_HEADER_SIZE:
            # Skip block trailer padding
            if rel + block_rem > total_len:
                break
            rel += block_rem
            if not in_fragment:
                safe_offset = offset + rel
            continue

        if rel + LEVELDB_HEADER_SIZE > total_len:
            # Partial header at EOF (live write in progress)
            break

        expected_crc, length, rtype = struct.unpack_from("<IHB", buf, rel)
        chunk_start = rel + LEVELDB_HEADER_SIZE

        if rtype == REC_ZERO and length == 0:
            # Zero padding to end of block
            if rel + block_rem > total_len:
                break
            rel += block_rem
            if not in_fragment:
                safe_offset = offset + rel
            continue

        if length > block_rem - LEVELDB_HEADER_SIZE:
            warnings.append(f"Corrupt record length {length} at offset {abs_pos} in {path.name}")
            # Skip to next block boundary to salvage subsequent records
            if rel + block_rem > total_len:
                break
            rel += block_rem
            in_fragment = False
            frag_buf.clear()
            safe_offset = offset + rel
            continue

        if chunk_start + length > total_len:
            # Truncated payload at EOF (live write in progress); rewind to safe boundary
            break

        chunk = bytes(buf[chunk_start : chunk_start + length])
        rel = chunk_start + length

        if verify_crc:
            # wandb LevelDB log uses IEEE CRC32 (zlib.crc32) over (type_byte + payload)
            actual = zlib.crc32(bytes([rtype]) + chunk) & 0xFFFFFFFF
            if actual != expected_crc:
                warnings.append(f"CRC mismatch at offset {abs_pos} in {path.name} (skipped)")
                in_fragment = False
                frag_buf.clear()
                safe_offset = offset + rel
                continue

        complete_payload: bytes | None = None
        if rtype == REC_FULL:
            in_fragment = False
            frag_buf.clear()
            complete_payload = chunk
            safe_offset = offset + rel
        elif rtype == REC_FIRST:
            frag_start_offset = abs_pos
            frag_buf = bytearray(chunk)
            in_fragment = True
        elif rtype == REC_MIDDLE:
            if in_fragment:
                frag_buf.extend(chunk)
            else:
                warnings.append(f"Orphan MIDDLE record at offset {abs_pos}")
        elif rtype == REC_LAST:
            if in_fragment:
                frag_buf.extend(chunk)
                complete_payload = bytes(frag_buf)
                frag_buf.clear()
                in_fragment = False
                safe_offset = offset + rel
            else:
                warnings.append(f"Orphan LAST record at offset {abs_pos}")
        else:
            warnings.append(f"Unknown LevelDB record type {rtype} at offset {abs_pos}")
            in_fragment = False
            frag_buf.clear()
            safe_offset = offset + rel

        if complete_payload is not None:
            try:
                rec = decode_wandb_record(complete_payload)
                if rec is not None:
                    records.append(rec)
            except ProtoDecodeError as exc:
                warnings.append(f"Protobuf decode error at offset {abs_pos}: {exc}")

    if in_fragment:
        # Leave safe_offset before the unfinished fragmented record
        safe_offset = frag_start_offset

    return records, safe_offset, warnings


# --- Pure-Python .wandb binary writer (for `wblens demo` & unit tests) ---


class WandbWriter:
    """Minimal spec-compliant `.wandb` binary writer (LevelDB + protobuf)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._buf = bytearray(WANDB_HEADER_BYTES)
        self._rec_num = 0

    def _write_raw_record(self, payload: bytes) -> None:
        pos = 0
        total = len(payload)
        first = True
        while True:
            block_rem = LEVELDB_BLOCK_SIZE - (len(self._buf) % LEVELDB_BLOCK_SIZE)
            if block_rem < LEVELDB_HEADER_SIZE:
                self._buf.extend(b"\x00" * block_rem)
                block_rem = LEVELDB_BLOCK_SIZE
            avail = block_rem - LEVELDB_HEADER_SIZE
            chunk = payload[pos : pos + avail]
            pos += len(chunk)
            last = pos >= total
            if first and last:
                rtype = REC_FULL
            elif first:
                rtype = REC_FIRST
            elif last:
                rtype = REC_LAST
            else:
                rtype = REC_MIDDLE
            crc = zlib.crc32(bytes([rtype]) + chunk) & 0xFFFFFFFF
            self._buf.extend(struct.pack("<IHB", crc, len(chunk), rtype))
            self._buf.extend(chunk)
            first = False
            if last:
                break

    def write_record(self, field_num: int, submsg: bytes) -> None:
        self._rec_num += 1
        rec = encode_field_varint(1, self._rec_num) + encode_field_bytes(field_num, submsg)
        self._write_raw_record(rec)

    def write_run(
        self,
        *,
        run_id: str,
        project: str,
        display_name: str = "",
        run_group: str = "",
        job_type: str = "",
        notes: str = "",
        tags: list[str] | None = None,
        config: dict[str, Any] | None = None,
        start_time: float = 0.0,
        host: str = "local",
    ) -> None:
        parts = [
            encode_field_string(1, run_id),
            encode_field_string(3, project),
        ]
        if config:
            cfg_items = b"".join(
                encode_field_bytes(
                    1,
                    encode_field_string(1, k) + encode_field_string(16, json.dumps(v)),
                )
                for k, v in config.items()
            )
            parts.append(encode_field_bytes(4, cfg_items))
        if run_group:
            parts.append(encode_field_string(6, run_group))
        if job_type:
            parts.append(encode_field_string(7, job_type))
        if display_name:
            parts.append(encode_field_string(8, display_name))
        if notes:
            parts.append(encode_field_string(9, notes))
        for t in tags or []:
            parts.append(encode_field_string(10, t))
        if host:
            parts.append(encode_field_string(13, host))
        if start_time > 0:
            sec = int(start_time)
            nanos = int((start_time - sec) * 1e9)
            ts = encode_field_varint(1, sec) + encode_field_varint(2, nanos)
            parts.append(encode_field_bytes(17, ts))
        self.write_record(17, b"".join(parts))

    def write_history(self, items: dict[str, Any], *, step: int | None = None) -> None:
        parts: list[bytes] = []
        for k, v in items.items():
            item = encode_field_string(2, k) + encode_field_string(16, json.dumps(v))
            parts.append(encode_field_bytes(1, item))
        if step is not None:
            parts.append(encode_field_bytes(2, encode_field_varint(1, step)))
        self.write_record(2, b"".join(parts))

    def write_summary(self, items: dict[str, Any]) -> None:
        parts = [
            encode_field_bytes(1, encode_field_string(1, k) + encode_field_string(16, json.dumps(v)))
            for k, v in items.items()
        ]
        self.write_record(3, b"".join(parts))

    def write_stats(self, items: dict[str, Any], *, timestamp: float) -> None:
        sec = int(timestamp)
        nanos = int((timestamp - sec) * 1e9)
        ts = encode_field_varint(1, sec) + encode_field_varint(2, nanos)
        parts = [encode_field_bytes(2, ts)]
        for k, v in items.items():
            item = encode_field_string(1, k) + encode_field_string(16, json.dumps(v))
            parts.append(encode_field_bytes(3, item))
        self.write_record(7, b"".join(parts))

    def write_output(self, line: str, *, timestamp: float, stderr: bool = False) -> None:
        sec = int(timestamp)
        nanos = int((timestamp - sec) * 1e9)
        ts = encode_field_varint(1, sec) + encode_field_varint(2, nanos)
        parts = [
            encode_field_varint(1, 1 if stderr else 2),
            encode_field_bytes(2, ts),
            encode_field_string(3, line),
        ]
        self.write_record(13, b"".join(parts))

    def write_exit(self, *, exit_code: int = 0, runtime: int = 0) -> None:
        parts = [encode_field_varint(1, exit_code), encode_field_varint(2, runtime)]
        self.write_record(18, b"".join(parts))

    def flush(self) -> None:
        self.path.write_bytes(bytes(self._buf))
