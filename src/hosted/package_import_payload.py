"""Compact representation for large validated payloads in an import plan."""
from __future__ import annotations

from dataclasses import dataclass
import io
import json
import zlib


@dataclass(frozen=True, slots=True)
class PackedJSON:
    compressed: bytes

    @classmethod
    def from_bytes(cls, encoded):
        return cls(zlib.compress(encoded, level=1))

    def unpack(self):
        return json.loads(self.encoded())

    def encoded(self):
        return zlib.decompress(self.compressed)


def pack_json(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                         allow_nan=False).encode('utf-8')
    return PackedJSON.from_bytes(encoded) if len(encoded) >= 64 * 1024 else value


def unpack_json(value):
    return value.unpack() if type(value) is PackedJSON else value


def canonical_plan_bytes(value, *, default):
    """Write validated payload fragments directly into the existing plan JSON."""
    output = io.BytesIO()
    encode = json.JSONEncoder(sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                              allow_nan=False, default=default).encode

    def emit(item):
        if type(item) is PackedJSON:
            output.write(item.encoded())
        elif type(item) is dict and (type(item.get('data')) is PackedJSON
                                     or 'batches' in item or 'items' in item):
            output.write(b'{')
            for index, (key, child) in enumerate(sorted(item.items())):
                if index:
                    output.write(b',')
                output.write(encode(key).encode('utf-8'))
                output.write(b':')
                emit(child)
            output.write(b'}')
        elif type(item) is list:
            output.write(b'[')
            for index, child in enumerate(item):
                if index:
                    output.write(b',')
                emit(child)
            output.write(b']')
        else:
            output.write(encode(item).encode('utf-8'))

    emit(value)
    return output.getvalue()

