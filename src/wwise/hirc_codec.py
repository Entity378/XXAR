# Counts are not stored: a list knows its own length, so an edited list writes the right count.

import math
import struct

_STRUCTS = {
    "u8": struct.Struct("<B"), "u16": struct.Struct("<H"), "u32": struct.Struct("<I"), "u64": struct.Struct("<Q"),
    "s8": struct.Struct("<b"), "s16": struct.Struct("<h"), "s32": struct.Struct("<i"),
    "f32": struct.Struct("<f"), "f64": struct.Struct("<d"),
}
_FLOAT_BITS = {"f32": "u32", "f64": "u64"}
_MAX_COUNT = 0x30000
_MAX_VAR_BYTES = 5


class HircLayoutError(ValueError):
    pass


class HircCodec:
    # A layout function calls the same methods in both directions: they read the bytes into the tree, or write the tree into bytes.

    def __init__(self, version: int, data: bytes = None, start: int = 0, end: int = None, tree: dict = None):
        self.version = version
        self.reading = tree is None
        self.data = data
        self.offset = start
        if end is not None:
            self.end = end
        elif data is not None:
            self.end = len(data)
        else:
            self.end = 0
        self.output = bytearray()
        self.node = {} if tree is None else tree
        self.checks = []

    def read_value(self, kind: str):
        if kind == "var":
            # Wwise packs these counts and ids in 7-bit groups, high group first, with the top bit set while more groups follow.
            value = 0
            for _ in range(_MAX_VAR_BYTES):
                if self.offset >= self.end:
                    raise HircLayoutError(f"object ends early at {self.offset}")
                byte = self.data[self.offset]
                self.offset += 1
                value = (value << 7) | (byte & 0x7F)
                if not byte & 0x80:
                    return value
            raise HircLayoutError("variable-length value too long")
        packer = _STRUCTS[kind]
        if self.offset + packer.size > self.end:
            raise HircLayoutError(f"object ends early at {self.offset}")
        value = packer.unpack_from(self.data, self.offset)[0]
        if kind in _FLOAT_BITS and math.isnan(value):
            # A NaN keeps its exact bits, which a float round trip could change.
            value = {"nan_bits": _STRUCTS[_FLOAT_BITS[kind]].unpack_from(self.data, self.offset)[0]}
        self.offset += packer.size
        return value

    def write_value(self, kind: str, value):
        if kind == "var":
            groups = [value & 0x7F]
            value >>= 7
            while value:
                groups.append(0x80 | (value & 0x7F))
                value >>= 7
            self.output += bytes(reversed(groups))
        elif isinstance(value, dict) and "nan_bits" in value:
            self.output += _STRUCTS[_FLOAT_BITS[kind]].pack(value["nan_bits"])
        else:
            self.output += _STRUCTS[kind].pack(value)

    def scalar(self, name: str, kind: str):
        if self.reading:
            value = self.read_value(kind)
            self.node[name] = value
            return value
        value = self.node[name]
        self.write_value(kind, value)
        return value

    def u8(self, name: str) -> int:
        return self.scalar(name, "u8")

    def u16(self, name: str) -> int:
        return self.scalar(name, "u16")

    def u32(self, name: str) -> int:
        return self.scalar(name, "u32")

    def s16(self, name: str) -> int:
        return self.scalar(name, "s16")

    def s32(self, name: str) -> int:
        return self.scalar(name, "s32")

    def f32(self, name: str) -> float:
        return self.scalar(name, "f32")

    def f64(self, name: str) -> float:
        return self.scalar(name, "f64")

    def var(self, name: str) -> int:
        return self.scalar(name, "var")

    def flags(self, name: str, kind: str, bits: dict) -> dict:
        if self.reading:
            value = self.read_value(kind)
            named = {}
            covered = 0
            for bit_name, (shift, width) in bits.items():
                mask = (1 << width) - 1
                field_value = (value >> shift) & mask
                named[bit_name] = bool(field_value) if width == 1 else field_value
                covered |= mask << shift
            named["other_bits"] = value & ~covered
            self.node[name] = named
            return named
        named = self.node[name]
        value = named.get("other_bits", 0)
        for bit_name, (shift, width) in bits.items():
            value |= (int(named[bit_name]) & ((1 << width) - 1)) << shift
        self.write_value(kind, value)
        return named

    def raw(self, name: str, size: int) -> str:
        if self.reading:
            if size < 0 or self.offset + size > self.end:
                raise HircLayoutError(f"object ends early at {self.offset}")
            value = self.data[self.offset:self.offset + size].hex()
            self.offset += size
            self.node[name] = value
            return value
        value = self.node[name]
        self.output += bytes.fromhex(value)
        return value

    def text(self, name: str, size: int):
        if self.reading:
            if size < 0 or self.offset + size > self.end:
                raise HircLayoutError(f"object ends early at {self.offset}")
            data = self.data[self.offset:self.offset + size]
            self.offset += size
            try:
                value = data.decode("utf-8")
            except UnicodeDecodeError:
                value = {"hex": data.hex()}
            self.node[name] = value
            return value
        value = self.node[name]
        self.output += bytes.fromhex(value["hex"]) if isinstance(value, dict) else value.encode("utf-8")
        return value

    def sized_text(self, name: str, size_kind: str):
        if self.reading:
            return self.text(name, self.read_value(size_kind))
        value = self.node[name]
        data = bytes.fromhex(value["hex"]) if isinstance(value, dict) else value.encode("utf-8")
        self.write_value(size_kind, len(data))
        self.output += data
        return value

    def count(self, name: str, kind: str) -> int:
        if self.reading:
            count = self.read_value(kind)
            if count > _MAX_COUNT:
                raise HircLayoutError(f"unlikely count {count} for {name}")
            return count
        count = len(self.node.get(name, ()))
        self.write_value(kind, count)
        return count

    def count_bytes(self, name: str, kind: str, item_size: int) -> int:
        if self.reading:
            size = self.read_value(kind)
            if size % item_size:
                raise HircLayoutError(f"{name} is {size} bytes, not a whole number of {item_size}-byte items")
            return size // item_size
        count = len(self.node.get(name, ()))
        self.write_value(kind, count * item_size)
        return count

    def total(self, name: str, kind: str, compute) -> int:
        # A number the tree already holds (like every item of a nested playlist), kept only if the bytes disagree with it.
        if self.reading:
            value = self.read_value(kind)
            self.checks.append((self.node, name, value, compute))
            return value
        value = self.node[name] if name in self.node else compute(self.node)
        self.write_value(kind, value)
        return value

    def values(self, name: str, count: int, kind: str) -> list:
        if self.reading:
            values = [self.read_value(kind) for _ in range(count)]
            self.node[name] = values
            return values
        values = self.node.get(name, [])
        for value in values:
            self.write_value(kind, value)
        return values

    def _inside(self, node: dict, layout):
        outer = self.node
        self.node = node
        try:
            layout(self)
        finally:
            self.node = outer

    def group(self, name: str, layout) -> dict:
        if self.reading:
            node = {}
            self.node[name] = node
        else:
            node = self.node[name]
        self._inside(node, layout)
        return node

    def list(self, name: str, count: int, layout) -> list:
        if self.reading:
            items = []
            for _ in range(count):
                item = {}
                self._inside(item, layout)
                items.append(item)
            self.node[name] = items
            return items
        items = self.node.get(name, [])
        for item in items:
            self._inside(item, layout)
        return items

    def columns(self, name: str, count: int, *column_layouts) -> list:
        if self.reading:
            items = [{} for _ in range(count)]
            self.node[name] = items
        else:
            items = self.node.get(name, [])
        for column_layout in column_layouts:
            for item in items:
                self._inside(item, column_layout)
        return items


def read_layout(layout, version: int, data: bytes, start: int = 0, end: int = None) -> dict:
    codec = HircCodec(version, data=data, start=start, end=end)
    layout(codec)
    if codec.offset != codec.end:
        raise HircLayoutError(f"{codec.end - codec.offset} bytes left unread")
    for node, name, value, compute in codec.checks:
        if compute(node) != value:
            node[name] = value
    return codec.node


def write_layout(layout, version: int, tree: dict) -> bytes:
    codec = HircCodec(version, tree=tree)
    layout(codec)
    return bytes(codec.output)
