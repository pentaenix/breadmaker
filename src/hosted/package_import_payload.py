"""Compact representation for large validated payloads in an import plan."""
from __future__ import annotations

from dataclasses import dataclass
import io
import json
import zlib


@dataclass(frozen=True, slots=True)
class PackedJSON:
    compressed: bytes
    size: int

    @classmethod
    def from_bytes(cls, encoded):
        return cls(zlib.compress(encoded, level=1), len(encoded))

    def unpack(self):
        return json.loads(self.encoded())

    def encoded(self):
        return zlib.decompress(self.compressed)

    def chunks(self):
        decoder = zlib.decompressobj()
        data = memoryview(self.compressed)
        chunk_size = 128 * 1024
        for offset in range(0, len(data), chunk_size):
            part = data[offset:offset + chunk_size]
            while part:
                yield decoder.decompress(part, chunk_size)
                part = decoder.unconsumed_tail
        yield decoder.flush()


def pack_json(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                         allow_nan=False).encode('utf-8')
    return PackedJSON.from_bytes(encoded) if len(encoded) >= 64 * 1024 else value


def unpack_json(value):
    return value.unpack() if type(value) is PackedJSON else value


def write_canonical_plan(value, write, *, default, write_packed=None):
    """Write validated payload fragments directly into the existing plan JSON."""
    encode = json.JSONEncoder(sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                              allow_nan=False, default=default).encode

    def emit(item):
        if type(item) is PackedJSON:
            if write_packed is not None:
                write_packed(item)
            else:
                for chunk in item.chunks():
                    write(chunk)
        elif type(item) is dict and (type(item.get('data')) is PackedJSON
                                     or 'batches' in item or 'items' in item):
            write(b'{')
            for index, (key, child) in enumerate(sorted(item.items())):
                if index:
                    write(b',')
                write(encode(key).encode('utf-8'))
                write(b':')
                emit(child)
            write(b'}')
        elif type(item) is list:
            write(b'[')
            for index, child in enumerate(item):
                if index:
                    write(b',')
                emit(child)
            write(b']')
        else:
            write(encode(item).encode('utf-8'))

    emit(value)


def canonical_plan_bytes(value, *, default):
    output = io.BytesIO()
    write_canonical_plan(value, output.write, default=default)
    return output.getvalue()


def canonical_plan_size(value, *, default):
    total = 0
    def count(fragment):
        nonlocal total
        total += len(fragment)
    def count_packed(fragment):
        nonlocal total
        total += fragment.size
    write_canonical_plan(value, count, default=default, write_packed=count_packed)
    return total

