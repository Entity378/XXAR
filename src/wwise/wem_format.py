# The fmt chunk WAVs and WEMs share, and the codec plugin a bank names for each WEM format the games use.
# A bank always names the codec of the WEM a source plays: in GI every Vorbis source has the Vorbis plugin and every PTADPCM one ADPCM.

import struct

from src.wwise.wem_ptadpcm import PTADPCM_FORMAT_TAG
from src.wwise.wem_vorbis import WWISE_VORBIS_FORMAT_TAG

VORBIS_PLUGIN_ID = 0x00040001
# PTADPCM took the place of ADPCM in Wwise 2019.1 and keeps its codec plugin.
ADPCM_PLUGIN_ID = 0x00020001
CODEC_PLUGIN_IDS = {WWISE_VORBIS_FORMAT_TAG: VORBIS_PLUGIN_ID, PTADPCM_FORMAT_TAG: ADPCM_PLUGIN_ID}


def riff_format(stream):
    # The format tag, the channels and the rate of a RIFF/WAVE file, WAV or WEM, or None when its fmt chunk can't be read.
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
