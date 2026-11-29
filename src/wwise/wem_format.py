# A bank always names the codec of the WEM a source plays: in GI every Vorbis source has the Vorbis plugin and every PTADPCM one ADPCM.

import struct

from src.wwise.wem_ptadpcm import PTADPCM_FORMAT_TAG
from src.wwise.wem_vorbis import WWISE_VORBIS_FORMAT_TAG, first_audio_packet_offset

VORBIS_PLUGIN_ID = 0x00040001
# PTADPCM took the place of ADPCM in Wwise 2019.1 and keeps its codec plugin.
ADPCM_PLUGIN_ID = 0x00020001
CODEC_PLUGIN_IDS = {WWISE_VORBIS_FORMAT_TAG: VORBIS_PLUGIN_ID, PTADPCM_FORMAT_TAG: ADPCM_PLUGIN_ID}
# The music tracks of the three games read a streamed WEM 100 ms ahead, and a bank names that much of the file for each source.
STREAM_LOOK_AHEAD_MS = 100


def riff_format(stream):
    header = stream.read(12)
    if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        return None
    while True:
        chunk_header = stream.read(8)
        if len(chunk_header) < 8:
            return None
        chunk_id = chunk_header[:4]
        chunk_size = struct.unpack("<I", chunk_header[4:])[0]
        if chunk_id == b"fmt ":
            fmt = stream.read(8)
            if len(fmt) < 8:
                return None
            format_tag, channels, sample_rate = struct.unpack("<HHI", fmt)
            return (format_tag, channels, sample_rate) if channels and sample_rate else None
        stream.seek(chunk_size + (chunk_size & 1), 1)


def streamed_media_size(stream):
    # The in-memory size Wwise writes for a streamed source: the WEM up to its first audio packet, then 100 ms of audio at its average rate.
    header = stream.read(12)
    if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        return None
    offset, fmt = 12, None
    while True:
        chunk_header = stream.read(8)
        if len(chunk_header) < 8:
            return None
        offset += 8
        if chunk_header[:4] == b"data":
            break
        chunk_size = struct.unpack("<I", chunk_header[4:])[0]
        body = stream.read(chunk_size + (chunk_size & 1))
        offset += chunk_size + (chunk_size & 1)
        if chunk_header[:4] == b"fmt ":
            fmt = body[:chunk_size]
    if fmt is None or len(fmt) < 16:
        return None
    format_tag = struct.unpack_from("<H", fmt)[0]
    average_bytes_per_second = struct.unpack_from("<I", fmt, 8)[0]
    audio_offset = first_audio_packet_offset(fmt) if format_tag == WWISE_VORBIS_FORMAT_TAG else 0
    if audio_offset is None:
        return None
    return offset + audio_offset + average_bytes_per_second * STREAM_LOOK_AHEAD_MS // 1000
