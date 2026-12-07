"""Bounded reading of the v3 project JSON envelope."""
from __future__ import annotations

import io
import json

from hosted.package_import_payload import PackedJSON, canonical_plan_size, write_canonical_plan

MAX_PROJECT_JSON_BYTES = 256 * 1024**2
MAX_OTHER_ENTRY_BYTES = 64 * 1024**2
_READ_SIZE = 64 * 1024
_WHITESPACE = ' \t\r\n'


class _Reader:
    def __init__(self, stream):
        self.stream = stream
        self.buffer = ''
        self.offset = 0
        self.eof = False
        self.decoder = json.JSONDecoder()

    def _read(self, size):
        part = self.stream.read(size)
        self.buffer += part
        self.eof = not part

    def peek(self):
        while True:
            while self.offset < len(self.buffer):
                char = self.buffer[self.offset]
                if char not in _WHITESPACE:
                    return char
                self.offset += 1
            if self.eof:
                return ''
            self.buffer = ''
            self.offset = 0
            self._read(_READ_SIZE)

    def take(self, token):
        if self.peek() != token:
            raise ValueError('HOSTED_PACKAGE_INVALID')
        self.offset += 1

    def value(self):
        self.peek()
        if self.eof:
            raise ValueError('HOSTED_PACKAGE_INVALID')
        try:
            value, end = self.decoder.raw_decode(self.buffer, self.offset)
            if end < len(self.buffer) and self.buffer[end] in _WHITESPACE + ',]}:':
                self.offset = end
                return value
        except json.JSONDecodeError:
            pass
        self.buffer = self.buffer[self.offset:]
        self.offset = 0
        while not self.eof:
            remaining = MAX_OTHER_ENTRY_BYTES + 1 - len(self.buffer)
            if remaining <= 0:
                raise ValueError('HOSTED_PACKAGE_EXPANDED_TOO_LARGE')
            self._read(min(remaining, max(_READ_SIZE, len(self.buffer))))
            try:
                value, end = self.decoder.raw_decode(self.buffer)
            except json.JSONDecodeError:
                continue
            if (end < len(self.buffer) and self.buffer[end] in _WHITESPACE + ',]}:') or (
                    end == len(self.buffer) and self.eof):
                self.offset = end
                return value
        raise ValueError('HOSTED_PACKAGE_INVALID')

    def members(self):
        self.take('{')
        seen = set()
        if self.peek() != '}':
            while True:
                key = self.value()
                if not isinstance(key, str) or key in seen:
                    raise ValueError('HOSTED_PACKAGE_INVALID')
                seen.add(key)
                self.take(':')
                yield key
                if self.peek() != ',':
                    break
                self.take(',')
        self.take('}')

    def items(self):
        self.take('[')
        if self.peek() != ']':
            while True:
                yield self.value()
                if self.peek() != ',':
                    break
                self.take(',')
        self.take(']')


def iter_entities(archive):
    """Yield one (logical type, record) at a time and validate the full envelope."""
    if archive.getinfo('project.json').file_size > MAX_PROJECT_JSON_BYTES:
        raise ValueError('HOSTED_PACKAGE_EXPANDED_TOO_LARGE')
    with archive.open('project.json') as member, io.TextIOWrapper(member, encoding='utf-8') as stream:
        reader = _Reader(stream)
        found = False
        for key in reader.members():
            if key != 'entities':
                reader.value()
                continue
            found = True
            for logical in reader.members():
                for record in reader.items():
                    yield logical, record
        if not found or reader.peek():
            raise ValueError('HOSTED_PACKAGE_INVALID')


def write_entities(stream, records):
    """Write the existing v3 wire format with a bounded serialization buffer."""
    used = 0
    encoder = json.JSONEncoder(sort_keys=True, ensure_ascii=False, separators=(',', ':'))

    def write_bytes(raw):
        nonlocal used
        used += len(raw)
        if len(raw) > MAX_OTHER_ENTRY_BYTES or used > MAX_PROJECT_JSON_BYTES:
            raise ValueError('HOSTED_PACKAGE_EXPANDED_TOO_LARGE')
        stream.write(raw)

    def write(text):
        write_bytes(text.encode('utf-8'))

    write('{"entities":{')
    for group_index, (logical, rows) in enumerate(sorted(records.items())):
        if group_index:
            write(',')
        write(encoder.encode(logical) + ':[')
        for row_index, row in enumerate(rows):
            if row_index:
                write(',')
            if type(row.get('data')) is PackedJSON:
                if canonical_plan_size(row, default=None) > MAX_OTHER_ENTRY_BYTES:
                    raise ValueError('HOSTED_PACKAGE_EXPANDED_TOO_LARGE')
                write_canonical_plan(row, write_bytes, default=None)
            else:
                write(encoder.encode(row))
        write(']')
    write('}}')
    return used

