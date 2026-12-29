"""Pure-Python stdlib Protobuf wire decoder & encoder for .wandb and TFRecord/tfevents.

Zero third-party dependencies. Optimized hot paths for single-byte varints and
wandb_internal.proto Record decoding (including Run, History, Summary, Config,
Stats, Output/OutputRaw, Files, Alert, Exit, and Header records).
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from typing import Any

WIRE_VARINT = 0
WIRE_64BIT = 1
WIRE_LEN = 2
WIRE_START_GROUP = 3
WIRE_END_GROUP = 4
WIRE_32BIT = 5


class ProtoDecodeError(ValueError):
    """Raised when a protobuf buffer is truncated or malformed."""


def read_varint(buf: bytes | memoryview, pos: int) -> tuple[int, int]:
    """Decode an unsigned base-128 varint starting at `pos` (fast path for 1-byte values)."""
    end = len(buf)
    if pos >= end:
        raise ProtoDecodeError("Truncated varint")
    b = buf[pos]
    pos += 1
    if b < 0x80:
        return b, pos
    result = b & 0x7F
    shift = 7
    while pos < end:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if b < 0x80:
            return result, pos
        shift += 7
        if shift > 70:
            raise ProtoDecodeError("Varint overflow (> 10 bytes)")
    raise ProtoDecodeError("Truncated varint")


def zigzag_decode(n: int) -> int:
    """Decode a protobuf sint32/sint64 zigzag value."""
    return (n >> 1) ^ -(n & 1)


def to_signed_int64(n: int) -> int:
    """Interpret unsigned 64-bit two's complement varint as signed int64."""
    n &= 0xFFFFFFFFFFFFFFFF
    return n - 0x10000000000000000 if n >= 0x8000000000000000 else n


def iter_fields(data: bytes | memoryview) -> list[tuple[int, int, Any]]:
    """Decode top-level protobuf fields into a list of (field_number, wire_type, raw_value)."""
    view = memoryview(data) if not isinstance(data, memoryview) else data
    pos = 0
    end = len(view)
    fields: list[tuple[int, int, Any]] = []
    append = fields.append
    while pos < end:
        b = view[pos]
        pos += 1
        if b < 0x80:
            tag = b
        else:
            tag = b & 0x7F
            shift = 7
            while True:
                if pos >= end:
                    raise ProtoDecodeError("Truncated varint tag")
                b = view[pos]
                pos += 1
                tag |= (b & 0x7F) << shift
                if b < 0x80:
                    break
                shift += 7
                if shift > 70:
                    raise ProtoDecodeError("Varint overflow")

        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 0:
            raise ProtoDecodeError("Invalid field number 0")

        if wire_type == WIRE_LEN:
            if pos >= end:
                raise ProtoDecodeError("Truncated length varint")
            lb = view[pos]
            pos += 1
            if lb < 0x80:
                length = lb
            else:
                length, pos = read_varint(view, pos - 1)
            if length < 0 or pos + length > end:
                raise ProtoDecodeError("Truncated length-delimited field")
            append((field_num, WIRE_LEN, bytes(view[pos : pos + length])))
            pos += length
        elif wire_type == WIRE_VARINT:
            val, pos = read_varint(view, pos)
            append((field_num, WIRE_VARINT, val))
        elif wire_type == WIRE_64BIT:
            if pos + 8 > end:
                raise ProtoDecodeError("Truncated 64-bit field")
            append((field_num, WIRE_64BIT, bytes(view[pos : pos + 8])))
            pos += 8
        elif wire_type == WIRE_32BIT:
            if pos + 4 > end:
                raise ProtoDecodeError("Truncated 32-bit field")
            append((field_num, WIRE_32BIT, bytes(view[pos : pos + 4])))
            pos += 4
        elif wire_type == WIRE_START_GROUP:
            depth = 1
            while depth > 0 and pos < end:
                gtag, pos = read_varint(view, pos)
                gw = gtag & 0x07
                if gw == WIRE_START_GROUP:
                    depth += 1
                elif gw == WIRE_END_GROUP:
                    depth -= 1
                elif gw == WIRE_VARINT:
                    _, pos = read_varint(view, pos)
                elif gw == WIRE_64BIT:
                    pos += 8
                elif gw == WIRE_LEN:
                    glen, pos = read_varint(view, pos)
                    pos += glen
                elif gw == WIRE_32BIT:
                    pos += 4
                else:
                    raise ProtoDecodeError(f"Unsupported wire type {gw} inside group")
        else:
            raise ProtoDecodeError(f"Unsupported wire type {wire_type}")
    return fields


# --- Protobuf wire encoder helpers ---


def encode_varint(val: int) -> bytes:
    """Encode an integer as unsigned 64-bit base-128 varint."""
    if val < 0:
        val &= 0xFFFFFFFFFFFFFFFF
    if val < 0x80:
        return bytes((val,))
    out = bytearray()
    while True:
        byte = val & 0x7F
        val >>= 7
        if val:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def encode_field_varint(field_num: int, val: int) -> bytes:
    return encode_varint((field_num << 3) | WIRE_VARINT) + encode_varint(val)


def encode_field_bytes(field_num: int, payload: bytes) -> bytes:
    return encode_varint((field_num << 3) | WIRE_LEN) + encode_varint(len(payload)) + payload


def encode_field_string(field_num: int, text: str) -> bytes:
    return encode_field_bytes(field_num, text.encode("utf-8"))


def encode_field_float(field_num: int, val: float) -> bytes:
    return encode_varint((field_num << 3) | WIRE_32BIT) + struct.pack("<f", val)


def encode_field_double(field_num: int, val: float) -> bytes:
    return encode_varint((field_num << 3) | WIRE_64BIT) + struct.pack("<d", val)


# --- wandb_internal.proto structured decoders ---


def _decode_str(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _parse_json_value(raw_json: str) -> Any:
    if not raw_json:
        return None
    # Fast path for common float/int JSON tokens inside high-frequency HistoryRecord
    c0 = raw_json[0]
    if c0 in "0123456789-":
        try:
            return int(raw_json) if ("." not in raw_json and "e" not in raw_json and "E" not in raw_json) else float(raw_json)
        except ValueError:
            pass
    try:
        return json.loads(raw_json)
    except (json.JSONDecodeError, ValueError):
        return raw_json


def _decode_timestamp(data: bytes) -> float:
    seconds = 0
    nanos = 0
    for fnum, wt, val in iter_fields(data):
        if fnum == 1 and wt == WIRE_VARINT:
            seconds = to_signed_int64(val)
        elif fnum == 2 and wt == WIRE_VARINT:
            nanos = to_signed_int64(val)
    return float(seconds) + float(nanos) * 1e-9


def _decode_kv_item(data: bytes) -> tuple[str, Any]:
    """Decode HistoryItem / SummaryItem / ConfigItem / StatsItem."""
    key = ""
    nested_key: list[str] = []
    value_json: str | None = None
    typed_val: Any = None
    has_typed = False

    for fnum, wt, val in iter_fields(data):
        if fnum == 1 and wt == WIRE_LEN:
            key = _decode_str(val)
        elif fnum == 2 and wt == WIRE_LEN:
            nested_key.append(_decode_str(val))
        elif fnum == 16 and wt == WIRE_LEN:
            value_json = _decode_str(val)
        elif fnum == 3 and wt == WIRE_VARINT:
            typed_val = None
            has_typed = True
        elif fnum == 4 and wt == WIRE_VARINT:
            typed_val = bool(val)
            has_typed = True
        elif fnum == 5 and wt == WIRE_VARINT:
            typed_val = zigzag_decode(val)
            has_typed = True
        elif fnum == 6 and wt == WIRE_64BIT:
            typed_val = struct.unpack("<d", val)[0]
            has_typed = True
        elif fnum == 7 and wt == WIRE_LEN:
            typed_val = _decode_str(val)
            has_typed = True
        elif fnum == 8 and wt == WIRE_LEN:
            typed_val = _parse_json_value(_decode_str(val))
            has_typed = True

    full_key = ".".join(nested_key) if nested_key else key
    if value_json is not None:
        return full_key, _parse_json_value(value_json)
    if has_typed:
        return full_key, typed_val
    return full_key, None


def _decode_kv_record(data: bytes) -> tuple[dict[str, Any], list[str]]:
    updates: dict[str, Any] = {}
    removes: list[str] = []
    for fnum, wt, val in iter_fields(data):
        if fnum == 1 and wt == WIRE_LEN:
            k, v = _decode_kv_item(val)
            if k:
                updates[k] = v
        elif fnum == 2 and wt == WIRE_LEN:
            k, _ = _decode_kv_item(val)
            if k:
                removes.append(k)
    return updates, removes


@dataclass(slots=True)
class ParsedRecord:
    """Normalized representation of a decoded wandb_internal.Record."""

    kind: str
    num: int = 0
    payload: dict[str, Any] = field(default_factory=dict)


def decode_wandb_record(data: bytes) -> ParsedRecord | None:
    """Decode a single `wandb_internal.Record` protobuf payload."""
    rec_num = 0
    kind = "unknown"
    payload: dict[str, Any] = {}

    for fnum, wt, val in iter_fields(data):
        if fnum == 1 and wt == WIRE_VARINT:
            rec_num = to_signed_int64(val)
        elif fnum == 2 and wt == WIRE_LEN:
            # HistoryRecord (most frequent — checked first)
            kind = "history"
            items: dict[str, Any] = {}
            step_num: int | None = None
            rel_ms: int | None = None
            for hf, hwt, hval in iter_fields(val):
                if hf == 1 and hwt == WIRE_LEN:
                    k, v = _decode_kv_item(hval)
                    if k:
                        items[k] = v
                elif hf == 2 and hwt == WIRE_LEN:
                    for sf, swt, sval in iter_fields(hval):
                        if sf == 1 and swt == WIRE_VARINT:
                            step_num = to_signed_int64(sval)
                elif hf == 3 and hwt == WIRE_VARINT:
                    rel_ms = to_signed_int64(hval)
            payload = {"items": items, "step": step_num, "relative_time_ms": rel_ms}
        elif fnum == 3 and wt == WIRE_LEN:
            kind = "summary"
            upd, rem = _decode_kv_record(val)
            payload = {"update": upd, "remove": rem}
        elif fnum == 7 and wt == WIRE_LEN:
            kind = "stats"
            ts = 0.0
            items = {}
            for sf, swt, sval in iter_fields(val):
                if sf == 2 and swt == WIRE_LEN:
                    ts = _decode_timestamp(sval)
                elif sf == 3 and swt == WIRE_LEN:
                    k, v = _decode_kv_item(sval)
                    if k:
                        items[k] = v
            payload = {"timestamp": ts, "items": items}
        elif fnum in (4, 13) and wt == WIRE_LEN:
            kind = "output"
            out_type = 2
            ts = 0.0
            line = ""
            for of, owt, oval in iter_fields(val):
                if of == 1 and owt == WIRE_VARINT:
                    out_type = oval
                elif of == 2 and owt == WIRE_LEN:
                    ts = _decode_timestamp(oval)
                elif of == 3 and owt == WIRE_LEN:
                    line = _decode_str(oval)
            payload = {"stream": "stderr" if out_type == 1 else "stdout", "timestamp": ts, "line": line}
        elif fnum == 5 and wt == WIRE_LEN:
            kind = "config"
            upd, rem = _decode_kv_record(val)
            payload = {"update": upd, "remove": rem}
        elif fnum == 17 and wt == WIRE_LEN:
            kind = "run"
            run_info: dict[str, Any] = {"tags": [], "config": {}, "summary": {}}
            for rf, rwt, rval in iter_fields(val):
                if rf == 1 and rwt == WIRE_LEN:
                    run_info["run_id"] = _decode_str(rval)
                elif rf == 2 and rwt == WIRE_LEN:
                    run_info["entity"] = _decode_str(rval)
                elif rf == 3 and rwt == WIRE_LEN:
                    run_info["project"] = _decode_str(rval)
                elif rf == 4 and rwt == WIRE_LEN:
                    upd, _ = _decode_kv_record(rval)
                    run_info["config"].update(upd)
                elif rf == 5 and rwt == WIRE_LEN:
                    upd, _ = _decode_kv_record(rval)
                    run_info["summary"].update(upd)
                elif rf == 6 and rwt == WIRE_LEN:
                    run_info["run_group"] = _decode_str(rval)
                elif rf == 7 and rwt == WIRE_LEN:
                    run_info["job_type"] = _decode_str(rval)
                elif rf == 8 and rwt == WIRE_LEN:
                    run_info["display_name"] = _decode_str(rval)
                elif rf == 9 and rwt == WIRE_LEN:
                    run_info["notes"] = _decode_str(rval)
                elif rf == 10 and rwt == WIRE_LEN:
                    run_info["tags"].append(_decode_str(rval))
                elif rf == 12 and rwt == WIRE_LEN:
                    run_info["sweep_id"] = _decode_str(rval)
                elif rf == 13 and rwt == WIRE_LEN:
                    run_info["host"] = _decode_str(rval)
                elif rf == 17 and rwt == WIRE_LEN:
                    run_info["start_time"] = _decode_timestamp(rval)
            payload = run_info
        elif fnum == 18 and wt == WIRE_LEN:
            kind = "exit"
            exit_code = 0
            runtime = 0
            rel_ms = 0
            for ef, ewt, eval_ in iter_fields(val):
                if ef == 1 and ewt == WIRE_VARINT:
                    exit_code = to_signed_int64(eval_)
                elif ef == 2 and ewt == WIRE_VARINT:
                    runtime = to_signed_int64(eval_)
                elif ef == 4 and ewt == WIRE_VARINT:
                    rel_ms = to_signed_int64(eval_)
            payload = {"exit_code": exit_code, "runtime": runtime, "relative_time_ms": rel_ms}
        elif fnum == 6 and wt == WIRE_LEN:
            kind = "files"
            paths: list[str] = []
            for ff, fwt, fval in iter_fields(val):
                if ff == 1 and fwt == WIRE_LEN:
                    for pff, pfwt, pfval in iter_fields(fval):
                        if pff == 1 and pfwt == WIRE_LEN:
                            paths.append(_decode_str(pfval))
            payload = {"paths": paths}
        elif fnum == 10 and wt == WIRE_LEN:
            # AlertRecord -> surface as log line
            kind = "output"
            title = ""
            text = ""
            level = "INFO"
            for af, awt, aval in iter_fields(val):
                if af == 1 and awt == WIRE_LEN:
                    title = _decode_str(aval)
                elif af == 2 and awt == WIRE_LEN:
                    text = _decode_str(aval)
                elif af == 3 and awt == WIRE_LEN:
                    level = _decode_str(aval)
            payload = {"stream": "stderr", "timestamp": 0.0, "line": f"[ALERT/{level}] {title}: {text}\n"}
        elif fnum == 21 and wt == WIRE_LEN:
            kind = "header"
            payload = {}

    if kind == "unknown":
        return None
    return ParsedRecord(kind=kind, num=rec_num, payload=payload)
