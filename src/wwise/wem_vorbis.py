# Writes a Wwise Vorbis WEM from an Ogg Vorbis stream, the inverse of ww2ogg, so converting audio needs no Wwise.
# At quality 10 libvorbis emits, for every mono and stereo rate up to 48 kHz, the setup Wwise writes byte for byte.

import functools
import struct

from src.system.subprocess_utils import get_bundled_resource

WWISE_VORBIS_FORMAT_TAG = 0xFFFF
SEEK_TABLE_GRANULARITY = 16384
# AkChannelConfig: the channel count, config type 1 (standard), then the speaker mask from bit 12.
CHANNEL_CONFIGS = {1: 0x4101, 2: 0x3102}
# Decoder memory Wwise writes (32-bit, 64-bit) for each setup, keyed by the setup's FNV-1 hash.
# Captured from Wwise 2023.1 for every setup libvorbis emits at quality 10; the games' own WEMs carry the same sizes.
DECODE_ALLOC_SIZES = {
    0x78EA42E2: (13788, 14032),  # mono, 1 to 14.75 kHz
    0xC574E4B8: (18892, 19332),  # mono, 15 to 25.75 kHz
    0x5BC4CA94: (21480, 21976),  # mono, 26 to 48 kHz
    0x67E92499: (9200, 9436),  # stereo, 1 to 14.75 kHz but 8.5 to 8.75
    0x5D6560F1: (9200, 9436),  # stereo, 8.5 to 8.75 kHz
    0x7FA9DD1F: (15920, 16360),  # stereo, 15 to 25.75 kHz
    0xA61035A7: (19776, 20272),  # stereo, 26 to 48 kHz
}
CODEBOOK_LIBRARY = ("vorbis_codebooks", "packed_codebooks_aoTuV_603.bin")

_FMT_FORMAT = "<HHIIHHHHI"
_FMT_EXTRA_SIZE = 0x30
_VORB_FORMAT = "<IIIHHIIHHIIIBB"
_CODEBOOK_SYNC = 0x564342


def fnv1_32(data):
    value = 2166136261
    for byte in data:
        value = (value * 16777619) & 0xFFFFFFFF
        value ^= byte
    return value


def _ilog(value):
    return value.bit_length()


def _lookup1_values(entries, dimensions):
    values = int(round(entries ** (1.0 / dimensions)))
    while values > 0 and values ** dimensions > entries:
        values -= 1
    while (values + 1) ** dimensions <= entries:
        values += 1
    return values


class _BitReader:

    def __init__(self, data, position=0):
        self.data = data
        self.position = position

    def read(self, bit_count):
        if bit_count == 0:
            return 0
        first_byte = self.position >> 3
        end_byte = (self.position + bit_count + 7) >> 3
        window = int.from_bytes(self.data[first_byte:end_byte], "little")
        value = (window >> (self.position & 7)) & ((1 << bit_count) - 1)
        self.position += bit_count
        return value


class _BitWriter:

    def __init__(self):
        self.value = 0
        self.position = 0

    def write(self, value, bit_count):
        self.value |= (value & ((1 << bit_count) - 1)) << self.position
        self.position += bit_count

    def to_bytes(self):
        return self.value.to_bytes((self.position + 7) >> 3, "little")


def _copy_bits(reader, writer, bit_count):
    value = reader.read(bit_count)
    writer.write(value, bit_count)
    return value


def _rebuild_packed_codebook(packed_book):
    reader = _BitReader(packed_book)
    writer = _BitWriter()
    dimensions = reader.read(4)
    entries = reader.read(14)
    writer.write(_CODEBOOK_SYNC, 24)
    writer.write(dimensions, 16)
    writer.write(entries, 24)
    if _copy_bits(reader, writer, 1):
        _copy_bits(reader, writer, 5)
        current_entry = 0
        while current_entry < entries:
            current_entry += _copy_bits(reader, writer, _ilog(entries - current_entry))
    else:
        codeword_length_bits = reader.read(3)
        sparse = _copy_bits(reader, writer, 1)
        for _ in range(entries):
            if not sparse or _copy_bits(reader, writer, 1):
                writer.write(reader.read(codeword_length_bits), 5)
    lookup_type = reader.read(1)
    writer.write(lookup_type, 4)
    if lookup_type == 1:
        _copy_bits(reader, writer, 64)
        value_bits = _copy_bits(reader, writer, 4) + 1
        _copy_bits(reader, writer, 1)
        _copy_bits(reader, writer, value_bits * _lookup1_values(entries, dimensions))
    if reader.position // 8 + 1 != len(packed_book):
        raise ValueError(f"packed codebook size mismatch: {reader.position} bits in {len(packed_book)} bytes")
    return writer.position, writer.value


@functools.cache
def _codebook_ids_by_standard_book():
    # Wwise's runtime holds these books and a setup names them by index: the aoTuV 6.03 set as ww2ogg packs it.
    path = get_bundled_resource(*CODEBOOK_LIBRARY)
    if path is None:
        raise FileNotFoundError("the Vorbis codebook table is missing from the app's resources")
    data = path.read_bytes()
    offsets_start = struct.unpack_from("<I", data, len(data) - 4)[0]
    offsets = struct.unpack_from(f"<{(len(data) - offsets_start) // 4}I", data, offsets_start)
    ids_by_standard_book = {}
    for book_id in range(len(offsets) - 1):
        standard_book = _rebuild_packed_codebook(data[offsets[book_id]:offsets[book_id + 1]])
        ids_by_standard_book.setdefault(standard_book, []).append(book_id)
    return ids_by_standard_book


def _read_standard_codebook(reader):
    start = reader.position
    if reader.read(24) != _CODEBOOK_SYNC:
        raise ValueError(f"codebook sync missing at bit {start}")
    dimensions = reader.read(16)
    entries = reader.read(24)
    if reader.read(1):
        reader.read(5)
        current_entry = 0
        while current_entry < entries:
            current_entry += reader.read(_ilog(entries - current_entry))
    else:
        sparse = reader.read(1)
        for _ in range(entries):
            if not sparse or reader.read(1):
                reader.read(5)
    lookup_type = reader.read(4)
    if lookup_type:
        reader.read(64)
        value_bits = reader.read(4) + 1
        reader.read(1)
        lookup_count = _lookup1_values(entries, dimensions) if lookup_type == 1 else entries * dimensions
        reader.read(value_bits * lookup_count)
    bit_count = reader.position - start
    return bit_count, _BitReader(reader.data, start).read(bit_count)


def _resolve_codebook_ids(candidates_per_book):
    # The table holds some books twice under different ids, and Wwise names the copy next to the setup's other books.
    resolved = [candidates[0] if len(candidates) == 1 else None for candidates in candidates_per_book]
    for index, candidates in enumerate(candidates_per_book):
        if resolved[index] is not None:
            continue
        previous_ids = [book_id for book_id in resolved[:index] if book_id is not None]
        next_ids = [book_id for book_id in resolved[index + 1:] if book_id is not None]
        reference = previous_ids[-1] if previous_ids else next_ids[0] if next_ids else candidates[0]
        resolved[index] = min(candidates, key=lambda book_id: abs(book_id - reference))
    return resolved


def _copy_floor1(reader, writer):
    partitions = _copy_bits(reader, writer, 5)
    partition_classes = [_copy_bits(reader, writer, 4) for _ in range(partitions)]
    class_dimensions = []
    for _ in range(max(partition_classes, default=-1) + 1):
        class_dimensions.append(_copy_bits(reader, writer, 3) + 1)
        subclasses = _copy_bits(reader, writer, 2)
        if subclasses:
            _copy_bits(reader, writer, 8)
        for _ in range(1 << subclasses):
            _copy_bits(reader, writer, 8)
    _copy_bits(reader, writer, 2)
    range_bits = _copy_bits(reader, writer, 4)
    for partition_class in partition_classes:
        for _ in range(class_dimensions[partition_class]):
            _copy_bits(reader, writer, range_bits)


def _copy_residue(reader, writer):
    _copy_bits(reader, writer, 24)
    _copy_bits(reader, writer, 24)
    _copy_bits(reader, writer, 24)
    classifications = _copy_bits(reader, writer, 6) + 1
    _copy_bits(reader, writer, 8)
    cascades = []
    for _ in range(classifications):
        low_bits = _copy_bits(reader, writer, 3)
        high_bits = 0
        if _copy_bits(reader, writer, 1):
            high_bits = _copy_bits(reader, writer, 5)
        cascades.append(high_bits * 8 + low_bits)
    for cascade in cascades:
        for bit in range(8):
            if cascade & (1 << bit):
                _copy_bits(reader, writer, 8)


def _copy_mapping(reader, writer, channels):
    submaps = 1
    if _copy_bits(reader, writer, 1):
        submaps = _copy_bits(reader, writer, 4) + 1
    if _copy_bits(reader, writer, 1):
        coupling_steps = _copy_bits(reader, writer, 8) + 1
        channel_bits = _ilog(channels - 1)
        for _ in range(coupling_steps):
            _copy_bits(reader, writer, channel_bits)
            _copy_bits(reader, writer, channel_bits)
    if _copy_bits(reader, writer, 2):
        raise ValueError("mapping reserved field is not zero")
    if submaps > 1:
        for _ in range(channels):
            _copy_bits(reader, writer, 4)
    for _ in range(submaps):
        _copy_bits(reader, writer, 8)
        _copy_bits(reader, writer, 8)
        _copy_bits(reader, writer, 8)


def _standard_setup_to_wwise(setup, channels):
    # Wwise drops what is fixed (the header, time domain, floor, mapping and window types) and names codebooks by id.
    reader = _BitReader(setup)
    writer = _BitWriter()
    if reader.read(8) != 5 or bytes(reader.read(8) for _ in range(6)) != b"vorbis":
        raise ValueError("not a Vorbis setup header")
    ids_by_standard_book = _codebook_ids_by_standard_book()
    codebook_count = _copy_bits(reader, writer, 8) + 1
    candidates_per_book = []
    for index in range(codebook_count):
        candidates = ids_by_standard_book.get(_read_standard_codebook(reader))
        if candidates is None:
            raise ValueError(f"codebook {index} is not in Wwise's codebook table")
        candidates_per_book.append(candidates)
    for book_id in _resolve_codebook_ids(candidates_per_book):
        writer.write(book_id, 10)
    for _ in range(reader.read(6) + 1):
        if reader.read(16):
            raise ValueError("time domain transform is not zero")
    for _ in range(_copy_bits(reader, writer, 6) + 1):
        if reader.read(16) != 1:
            raise ValueError("only floor type 1 has a Wwise form")
        _copy_floor1(reader, writer)
    for _ in range(_copy_bits(reader, writer, 6) + 1):
        writer.write(reader.read(16), 2)
        _copy_residue(reader, writer)
    for _ in range(_copy_bits(reader, writer, 6) + 1):
        if reader.read(16):
            raise ValueError("mapping type is not zero")
        _copy_mapping(reader, writer, channels)
    blockflags = []
    for _ in range(_copy_bits(reader, writer, 6) + 1):
        blockflags.append(_copy_bits(reader, writer, 1))
        if reader.read(16) or reader.read(16):
            raise ValueError("mode window or transform type is not zero")
        _copy_bits(reader, writer, 8)
    if reader.read(1) != 1:
        raise ValueError("setup framing bit missing")
    return writer.to_bytes(), blockflags


def _read_ogg_packets(data):
    # Each packet with the granule of the page it ends on, or None when another packet ends after it on that page.
    packets = []
    pending = bytearray()
    position = 0
    while position < len(data):
        if data[position:position + 4] != b"OggS":
            raise ValueError(f"Ogg page sync missing at byte {position}")
        granule = struct.unpack_from("<q", data, position + 6)[0]
        segment_count = data[position + 26]
        lacing = data[position + 27:position + 27 + segment_count]
        body = position + 27 + segment_count
        completed_on_page = None
        for lace in lacing:
            pending += data[body:body + lace]
            body += lace
            if lace < 255:
                packets.append([bytes(pending), None])
                pending = bytearray()
                completed_on_page = packets[-1]
        if completed_on_page is not None:
            completed_on_page[1] = granule
        position = body
    return packets


def _strip_audio_packet(packet, mode_bits, blockflags):
    # Wwise drops the packet type bit and a long block's two window flags, which its decoder rebuilds from the neighbours.
    value = int.from_bytes(packet, "little")
    if value & 1:
        raise ValueError("audio packet with the header type bit")
    mode = (value >> 1) & ((1 << mode_bits) - 1)
    window_flags = None
    if blockflags[mode]:
        window_flags = ((value >> (1 + mode_bits)) & 1, (value >> (2 + mode_bits)) & 1)
        rest = value >> (3 + mode_bits)
    else:
        rest = value >> (1 + mode_bits)
    return (mode | (rest << mode_bits)).to_bytes(len(packet), "little"), blockflags[mode], window_flags


def _packet_samples(packet_blockflags, blocksizes):
    samples = []
    previous_size = None
    for blockflag in packet_blockflags:
        size = blocksizes[blockflag]
        samples.append(0 if previous_size is None else (previous_size + size) // 4)
        previous_size = size
    return samples


def _build_seek_table(packet_sizes, samples, first_packet_offset):
    # An entry at the first packet whose end lies 16384 samples past the last entry; offsets count from the setup.
    entries = []
    granule = 0
    last_entry_granule = 0
    last_entry_offset = 0
    offset = first_packet_offset
    for size, sample_count in zip(packet_sizes, samples):
        granule += sample_count
        if granule - last_entry_granule >= SEEK_TABLE_GRANULARITY:
            entries.append((granule - last_entry_granule, offset - last_entry_offset))
            last_entry_granule = granule
            last_entry_offset = offset
        offset += 2 + size
    return entries, offset


def ogg_vorbis_to_wem(ogg_data):
    packets = _read_ogg_packets(ogg_data)
    if len(packets) < 4 or packets[0][0][:7] != b"\x01vorbis":
        raise ValueError("not an Ogg Vorbis stream with audio")
    identification = packets[0][0]
    channels = identification[11]
    if channels not in CHANNEL_CONFIGS:
        raise ValueError(f"{channels} channels: Wwise's Vorbis codebooks only cover mono and stereo")
    sample_rate = struct.unpack_from("<I", identification, 12)[0]
    blocksize_exps = (identification[28] & 0x0F, identification[28] >> 4)
    wwise_setup, blockflags = _standard_setup_to_wwise(packets[2][0], channels)
    setup_hash = fnv1_32(wwise_setup)
    if setup_hash not in DECODE_ALLOC_SIZES:
        raise ValueError(f"no Wwise decoder size is known for the Vorbis setup {setup_hash:#010x}")
    mode_bits = _ilog(len(blockflags) - 1)

    audio_packets = [packet for packet, _ in packets[3:]]
    stripped_packets = []
    packet_blockflags = []
    window_flags = []
    for packet in audio_packets:
        stripped, blockflag, flags = _strip_audio_packet(packet, mode_bits, blockflags)
        stripped_packets.append(stripped)
        packet_blockflags.append(blockflag)
        window_flags.append(flags)
    # Past either end of the stream every decoder guesses the flags, but those half-windows are never played.
    for index, flags in enumerate(window_flags):
        if flags is None:
            continue
        if index > 0 and flags[0] != packet_blockflags[index - 1]:
            raise ValueError(f"packet {index} has a previous-window flag Wwise cannot rebuild")
        if index + 1 < len(packet_blockflags) and flags[1] != packet_blockflags[index + 1]:
            raise ValueError(f"packet {index} has a next-window flag Wwise cannot rebuild")
    # With both block sizes equal Wwise leaves the packets whole, type bit included, as in the game's low-rate WEMs.
    wem_packets = audio_packets if blocksize_exps[0] == blocksize_exps[1] else stripped_packets

    total_frames = packets[-1][1]
    if total_frames is None:
        raise ValueError("the last Ogg packet carries no granule")
    samples = _packet_samples(packet_blockflags, (1 << blocksize_exps[0], 1 << blocksize_exps[1]))
    last_granule_extra = sum(samples) - total_frames
    if not 0 <= last_granule_extra < 1 << blocksize_exps[1]:
        raise ValueError(f"the final granule {total_frames} does not fit the {sum(samples)} decoded samples")

    first_packet_offset = 2 + len(wwise_setup)
    seek_entries, stream_end = _build_seek_table([len(packet) for packet in wem_packets], samples, first_packet_offset)
    if any(frames > 0xFFFF or byte_count > 0xFFFF for frames, byte_count in seek_entries):
        raise ValueError("a seek table step does not fit 16 bits")
    seek_table_size = 4 * len(seek_entries)
    data_parts = [struct.pack("<HH", frames, byte_count) for frames, byte_count in seek_entries]
    data_parts.append(struct.pack("<H", len(wwise_setup)) + wwise_setup)
    for packet in wem_packets:
        data_parts.append(struct.pack("<H", len(packet)) + packet)
    data_chunk = b"".join(data_parts)

    decode_alloc_size, decode_x64_alloc_size = DECODE_ALLOC_SIZES[setup_hash]
    avg_bytes_per_second = stream_end * sample_rate // total_frames
    # The vorb fields sit inside fmt; loop start and end point at the first audio packet and the end of the stream.
    fmt_chunk = struct.pack(_FMT_FORMAT, WWISE_VORBIS_FORMAT_TAG, channels, sample_rate, avg_bytes_per_second, 0, 0,
                            _FMT_EXTRA_SIZE, 0, CHANNEL_CONFIGS[channels])
    fmt_chunk += struct.pack(_VORB_FORMAT, total_frames, first_packet_offset, stream_end, 0, last_granule_extra,
                             seek_table_size, seek_table_size + first_packet_offset, max(len(packet) for packet in wem_packets),
                             last_granule_extra, decode_alloc_size, decode_x64_alloc_size, setup_hash, *blocksize_exps)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt_chunk)) + fmt_chunk + b"data" + struct.pack("<I", len(data_chunk)) + data_chunk
    return b"RIFF" + struct.pack("<I", len(body)) + body
