"""Binary UVM report index. All offsets refer to the original file."""
import mmap
import re
import struct
from collections import Counter

ENTRY = struct.Struct("<QI")
BLOCK = 8192
HEADER = re.compile(rb"UVM_(INFO|WARNING|ERROR|FATAL)\b[^\r\n]*?[ \t]+\[([^\]\r\n]*)\]")
TIME = re.compile(rb"@\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*(?:fs|ps|ns|us|ms|s)?)\s*:")
PREFIX = re.compile(rb"[ \t]*(?:#[ \t]*)?")
def decode(value):
    return value.decode("utf-8", "replace")

class Index:
    def __init__(self, file, scratch, progress=lambda pos, size: None):
        self.file = file
        self.size = file.seek(0, 2)
        self.data = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) if self.size else b""
        self.table = None
        self.count = 0
        self.groups = []
        self.counts = Counter()
        self.blocks = []
        codes = {}
        buffer = bytearray()
        members = set()

        def flush():
            scratch.write(buffer)
            self.blocks.append(frozenset(members))
            members.clear()
            buffer.clear()

        def add(start, group):
            if group not in codes:
                codes[group] = len(self.groups)
                self.groups.append(group)
            code = codes[group]
            members.add(code)
            buffer.extend(ENTRY.pack(start, code))
            self.counts[code] += 1
            self.count += 1
            if self.count % BLOCK == 0:
                flush()

        pos = 0
        while pos < self.size:
            limit = min(self.size, pos + (16 << 20))
            hit = self.data.find(b"UVM_", pos, min(self.size, limit + 3))
            if hit < 0:
                pos = limit
                progress(pos, self.size)
                continue
            pos = hit + 4
            start = self.data.rfind(b"\n", max(0, hit - 256), hit) + 1
            prefix_start = 3 if start == 0 and self.data[:3] == b"\xef\xbb\xbf" else start
            if hit - start > 255 or not PREFIX.fullmatch(self.data, prefix_start, hit):
                continue
            match = HEADER.match(self.data, hit, min(self.size, hit + 65536))
            if not match:
                continue
            if not self.count and start:
                add(0, ("TEXT", ""))
            add(start, (decode(match[1]), decode(match[2])))
            if self.count % BLOCK == 0:
                progress(start, self.size)
        if self.size and not self.count:
            add(0, ("TEXT", ""))
        if buffer:
            flush()
        scratch.flush()
        if self.count:
            self.table = mmap.mmap(scratch.fileno(), 0, access=mmap.ACCESS_READ)

    def entry(self, n):
        if n == self.count:
            return self.size, -1
        return ENTRY.unpack_from(self.table, n * ENTRY.size)

    def seek_visible(self, n, step, hidden):
        while 0 <= n < self.count:
            block = n // BLOCK
            if self.blocks[block] <= hidden:
                n = (block + 1) * BLOCK if step > 0 else block * BLOCK - 1
            elif self.entry(n)[1] not in hidden:
                return n
            else:
                n += step
        return None

    def close(self):
        if self.table is not None:
            self.table.close()
        if self.size:
            self.data.close()
