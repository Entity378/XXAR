from collections import OrderedDict
from io import BytesIO
from struct import error as struct_error
from struct import pack, unpack

from src.system.logger import get_logger

logger = get_logger(__name__)


def align16(x):
    return (16 - (x % 16)) % 16


class WEM:
    def __init__(self, data):
        self.data = data

    def __len__(self):
        return len(self.data)

    def getdata(self):
        return self.data


class BKHD:
    def __init__(self, data):
        self.data = data
        self.tag = b"BKHD"

    def __len__(self):
        return len(self.data.getvalue())

    def getdata(self):
        return self.tag + pack("<I", len(self)) + self.data.getvalue()


class DIDX:
    def __init__(self, data):
        self.tag = b"DIDX"
        self.data = data
        self.wem_sizes = OrderedDict()
        self.wem_offsets = OrderedDict()

        num_entries = int(len(self) / 0xC)
        for i in range(num_entries):
            wem_id = unpack("<I", self.data.read(4))[0]
            offset = unpack("<I", self.data.read(4))[0]
            size = unpack("<I", self.data.read(4))[0]
            self.wem_offsets[wem_id] = offset
            self.wem_sizes[wem_id] = size

    def __len__(self):
        return len(self.data.getvalue())

    def setdata(self, new_offsets):
        self.data = BytesIO()
        for wem_id in new_offsets:
            self.data.write(pack("<I", wem_id))
            self.data.write(pack("<I", new_offsets[wem_id][0]))
            self.data.write(pack("<I", new_offsets[wem_id][1]))
        self.data.seek(0)

    def getdata(self):
        return self.tag + pack("<I", len(self)) + self.data.getvalue()


class DATA:
    def __init__(self, data):
        self.tag = b"DATA"
        self.data = data
        self.wem_data = OrderedDict()
        self.start_pos = 0

    def __len__(self):
        return len(self.data.getvalue())

    def split(self, didx_data):
        for wem_id in didx_data.wem_sizes:
            self.data.seek(didx_data.wem_offsets[wem_id])
            wem_bytes = self.data.read(didx_data.wem_sizes[wem_id])
            self.wem_data[wem_id] = WEM(wem_bytes)

    def setdata(self):
        wem_offsets = OrderedDict()
        wems = list(self.wem_data.keys())
        self.data = BytesIO()
        curr_location = 0

        for i, wem_id in enumerate(wems):
            wem_offsets[wem_id] = (curr_location, len(self.wem_data[wem_id]))

            self.data.write(self.wem_data[wem_id].getdata())
            curr_location += len(self.wem_data[wem_id])

            if i == 0 and i != len(wems) - 1:
                file_padding = align16(len(self.wem_data[wem_id]) + self.start_pos)
            elif i != len(wems) - 1:
                file_padding = align16(len(self.wem_data[wem_id]))
            else:
                file_padding = 0

            if file_padding != 0:
                self.data.write(b"\x00" * file_padding)
            curr_location += file_padding

        return wem_offsets

    def getdata(self):
        return self.tag + pack("<I", len(self)) + self.data.getvalue()


class HIRC:
    def __init__(self, data):
        self.tag = b"HIRC"
        self.data = data
        self.entries = unpack("<I", data.read(4))[0]
        self.data = BytesIO(self.data.read())

    def __len__(self):
        return len(self.data.getvalue()) + 4

    def getdata(self):
        return self.tag + pack("<I", len(self)) + pack("<I", self.entries) + self.data.getvalue()


class RawChunk:
    # A chunk BNKFile does not parse (STID, INIT, STMG, ENVS, PLAT...), written back byte for byte.

    def __init__(self, tag, data):
        self.tag = tag
        self.data = data

    def __len__(self):
        return len(self.data.getvalue())

    def getdata(self):
        return self.tag + pack("<I", len(self)) + self.data.getvalue()


class BNKFile:
    def __init__(self, bnk_path=None, bnk_bytes=None):
        self.data = OrderedDict()

        if bnk_path:
            with open(bnk_path, "rb") as f:
                self._parse_bnk(f)
        elif bnk_bytes:
            self._parse_bnk(BytesIO(bnk_bytes))

    def _parse_bnk(self, stream):
        magic = stream.read(4)
        if magic != b"BKHD":
            raise ValueError(f"Invalid bank file: expected BKHD, got {magic}")

        stream.seek(0)

        while True:
            try:
                tag = stream.read(4)
                if len(tag) < 4:
                    break

                tag_str = tag.decode("ascii")
                size = unpack("<I", stream.read(4))[0]
                chunk_data = BytesIO(stream.read(size))

                if tag_str == "BKHD":
                    self.data["BKHD"] = BKHD(chunk_data)
                elif tag_str == "DIDX":
                    self.data["DIDX"] = DIDX(chunk_data)
                elif tag_str == "DATA":
                    self.data["DATA"] = DATA(chunk_data)
                elif tag_str == "HIRC":
                    self.data["HIRC"] = HIRC(chunk_data)
                else:
                    logger.debug(f"  Unknown bank chunk: {tag_str} ({size} bytes)")
                    self.data[tag_str] = RawChunk(tag, chunk_data)

            except (struct_error, UnicodeDecodeError):
                break

        if "DATA" in self.data and "DIDX" in self.data:
            self.data["DATA"].split(self.data["DIDX"])

    def list_wems(self):
        if "DATA" not in self.data or self.data["DATA"] is None:
            return []
        return list(self.data["DATA"].wem_data.keys())

    def extract_wem(self, wem_id, output_path=None):
        if "DATA" not in self.data:
            raise ValueError("Bank has no DATA section")

        if wem_id not in self.data["DATA"].wem_data:
            raise KeyError(f"WEM ID {wem_id} not found in bank")

        wem_data = self.data["DATA"].wem_data[wem_id].getdata()

        if output_path:
            with open(output_path, "wb") as f:
                f.write(wem_data)

        return wem_data

    def replace_wem(self, wem_id, wem_path=None, wem_bytes=None):
        if "DATA" not in self.data:
            raise ValueError("Bank has no DATA section")

        if wem_path:
            with open(wem_path, "rb") as f:
                wem_bytes = f.read()
        elif wem_bytes is None:
            raise ValueError("Must provide either wem_path or wem_bytes")

        if wem_id not in self.data["DATA"].wem_data:
            raise KeyError(f"WEM ID {wem_id} not found in bank. Available IDs: {self.list_wems()}")

        self.data["DATA"].wem_data[wem_id] = WEM(wem_bytes)

        self._correct_offsets()

        logger.info(f"  Replaced WEM {wem_id} in bank ({len(wem_bytes)} bytes)")

    def _ensure_media_chunks(self):
        # A bank that embeds no WEM gets its DIDX and DATA right after BKHD, where Wwise writes them and _correct_offsets expects them.
        if "DATA" in self.data:
            return
        chunks = OrderedDict()
        for tag, chunk in self.data.items():
            chunks[tag] = chunk
            if tag == "BKHD":
                chunks["DIDX"] = DIDX(BytesIO())
                chunks["DATA"] = DATA(BytesIO())
        self.data = chunks

    def add_wem(self, wem_id, wem_bytes):
        self._ensure_media_chunks()
        self.data["DATA"].wem_data[wem_id] = WEM(wem_bytes)
        self._correct_offsets()

    def set_wems(self, wem_bytes_by_id):
        self._ensure_media_chunks()
        wem_data = OrderedDict()
        for wem_id, wem_bytes in wem_bytes_by_id.items():
            wem_data[wem_id] = WEM(wem_bytes)
        self.data["DATA"].wem_data = wem_data
        self._correct_offsets()

    def remove_wem(self, wem_id):
        if "DATA" not in self.data:
            return False

        if wem_id not in self.data["DATA"].wem_data:
            return False

        del self.data["DATA"].wem_data[wem_id]
        self._correct_offsets()
        logger.info(f"  Removed WEM {wem_id} from bank")
        return True

    def _correct_offsets(self):
        if self.data is None:
            return

        # The DIDX size comes from the actual WEM count, 12 bytes each, not from the stale DIDX buffer.
        didx_size = len(self.data["DATA"].wem_data) * 0xC
        # Wwise pads BKHD with zeros past its 20 bytes of fields so that the WEMs of DATA start on 16 bytes, so another WEM count moves the padding.
        bkhd_fields = self.data["BKHD"].data.getvalue()[:20]
        data_start = 8 + len(bkhd_fields) + 8 + didx_size + 8
        padding = align16(data_start)
        padded_bkhd = bkhd_fields + bytes(padding)
        self.data["BKHD"].data = BytesIO(padded_bkhd)
        self.data["DATA"].start_pos = data_start + padding

        new_wem_offsets = self.data["DATA"].setdata()

        self.data["DIDX"].setdata(new_wem_offsets)

    def get_bytes(self):
        result = bytearray()
        for section in self.data.values():
            result.extend(section.getdata())
        return bytes(result)
