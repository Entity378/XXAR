# The table and the frame layout are those of vgmstream's decoder, and a Viterbi search over the table rows picks the nibbles.

import math
import struct

import numpy as np

from src.wwise.wem_vorbis import CHANNEL_CONFIGS

PTADPCM_FORMAT_TAG = 0x8311
SAMPLES_PER_FRAME = 64
NIBBLES_PER_FRAME = SAMPLES_PER_FRAME - 2
# A channel's frame holds its first two samples whole, the table row its nibbles start on, then the nibbles, low one first.
FRAME_SIZE = 5 + NIBBLES_PER_FRAME // 2
# Frames searched at once, which keeps the memory of a long file flat.
FRAMES_PER_BATCH = 4096

# For each row, the step every nibble adds to the prediction (twice the previous sample minus the one before) and the next row.
STEPS = np.array([
    [-14, -10, -7, -5, -3, -2, -1, 0, 0, 1, 2, 3, 5, 7, 10, 14],
    [-28, -20, -14, -10, -7, -5, -3, -1, 1, 3, 5, 7, 10, 14, 20, 28],
    [-56, -40, -28, -20, -14, -10, -6, -2, 2, 6, 10, 14, 20, 28, 40, 56],
    [-112, -80, -56, -40, -28, -20, -12, -4, 4, 12, 20, 28, 40, 56, 80, 112],
    [-224, -160, -112, -80, -56, -40, -24, -8, 8, 24, 40, 56, 80, 112, 160, 224],
    [-448, -320, -224, -160, -112, -80, -48, -16, 16, 48, 80, 112, 160, 224, 320, 448],
    [-896, -640, -448, -320, -224, -160, -96, -32, 32, 96, 160, 224, 320, 448, 640, 896],
    [-1792, -1280, -896, -640, -448, -320, -192, -64, 64, 192, 320, 448, 640, 896, 1280, 1792],
    [-3584, -2560, -1792, -1280, -896, -640, -384, -128, 128, 384, 640, 896, 1280, 1792, 2560, 3584],
    [-7168, -5120, -3584, -2560, -1792, -1280, -768, -256, 256, 768, 1280, 1792, 2560, 3584, 5120, 7168],
    [-14336, -10240, -7168, -5120, -3584, -2560, -1536, -512, 512, 1536, 2560, 3584, 5120, 7168, 10240, 14336],
    [-28672, -20480, -14336, -10240, -7168, -5120, -3072, -1024, 1024, 3072, 5120, 7168, 10240, 14336, 20480, 28672],
], dtype=np.int64)
NEXT_ROWS = np.array([
    [2, 2, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 2, 2],
    [3, 3, 2, 2, 1, 1, 1, 0, 0, 1, 1, 1, 2, 2, 3, 3],
    [4, 4, 3, 3, 2, 2, 2, 1, 1, 2, 2, 2, 3, 3, 4, 4],
    [5, 5, 4, 4, 3, 3, 3, 2, 2, 3, 3, 3, 4, 4, 5, 5],
    [6, 6, 5, 5, 4, 4, 4, 3, 3, 4, 4, 4, 5, 5, 6, 6],
    [7, 7, 6, 6, 5, 5, 5, 4, 4, 5, 5, 5, 6, 6, 7, 7],
    [8, 8, 7, 7, 6, 6, 6, 5, 5, 6, 6, 6, 7, 7, 8, 8],
    [9, 9, 8, 8, 7, 7, 7, 6, 6, 7, 7, 7, 8, 8, 9, 9],
    [10, 10, 9, 9, 8, 8, 8, 7, 7, 8, 8, 8, 9, 9, 10, 10],
    [11, 11, 10, 10, 9, 9, 9, 8, 8, 9, 9, 9, 10, 10, 11, 11],
    [11, 11, 11, 11, 10, 10, 10, 9, 9, 10, 10, 10, 11, 11, 11, 11],
    [11, 11, 11, 11, 11, 11, 11, 10, 10, 11, 11, 11, 11, 11, 11, 11],
], dtype=np.int64)
ROW_COUNT = len(STEPS)

_FMT_FORMAT = "<HHIIHHHHI"
_BITS_PER_SAMPLE = 4
_FMT_EXTRA_SIZE = 6
_UNREACHABLE = np.iinfo(np.int64).max // 4


def _candidates_into_rows():
    # For each row, the index (parent row * 16 + nibble) of every candidate that leads to it.
    # A row reached by fewer candidates points its other places at an extra total that is never the least.
    pairs = [[parent * 16 + nibble for parent in range(ROW_COUNT) for nibble in range(16) if NEXT_ROWS[parent, nibble] == row]
             for row in range(ROW_COUNT)]
    width = max(len(row_pairs) for row_pairs in pairs)
    return np.array([row_pairs + [ROW_COUNT * 16] * (width - len(row_pairs)) for row_pairs in pairs])


_CANDIDATES_INTO_ROWS = _candidates_into_rows()


def _search_frames(frames):
    # Each step keeps, for every table row, the path with the least squared error that ends on it.
    # Two paths without error that end on the same row are the same path, so PTADPCM audio always gets its own samples back.
    frame_count = len(frames)
    previous = np.repeat(frames[:, 1:2], ROW_COUNT, axis=1)
    before_previous = np.repeat(frames[:, 0:1], ROW_COUNT, axis=1)
    squared_error = np.zeros((frame_count, ROW_COUNT), dtype=np.int64)
    totals = np.full((frame_count, ROW_COUNT * 16 + 1), _UNREACHABLE, dtype=np.int64)
    rows = np.arange(ROW_COUNT)
    chosen_by_step = []
    for position in range(2, SAMPLES_PER_FRAME):
        candidates = np.clip((2 * previous - before_previous)[..., None] + STEPS, -32768, 32767).reshape(frame_count, -1)
        totals[:, :-1] = np.repeat(squared_error, 16, axis=1) + (candidates - frames[:, position, None]) ** 2
        chosen = _CANDIDATES_INTO_ROWS[rows, np.argmin(totals[:, _CANDIDATES_INTO_ROWS], axis=2)]
        before_previous = np.take_along_axis(previous, chosen // 16, axis=1)
        previous = np.take_along_axis(candidates, chosen, axis=1)
        squared_error = np.take_along_axis(totals, chosen, axis=1)
        chosen_by_step.append(chosen.astype(np.uint8))
    row = np.argmin(squared_error, axis=1)
    nibbles = np.empty((frame_count, NIBBLES_PER_FRAME), dtype=np.uint8)
    frame_indexes = np.arange(frame_count)
    for step in range(NIBBLES_PER_FRAME - 1, -1, -1):
        chosen = chosen_by_step[step][frame_indexes, row]
        nibbles[:, step] = chosen % 16
        row = chosen // 16
    # Back at the first step a path's row is the one it started on.
    return row.astype(np.uint8), nibbles


def _channel_frames(samples):
    frame_count = max(1, math.ceil(len(samples) / SAMPLES_PER_FRAME))
    padded = np.zeros(frame_count * SAMPLES_PER_FRAME, dtype=np.int64)
    padded[:len(samples)] = samples
    frames = padded.reshape(frame_count, SAMPLES_PER_FRAME)
    encoded = np.empty((frame_count, FRAME_SIZE), dtype=np.uint8)
    for first in range(0, frame_count, FRAMES_PER_BATCH):
        batch = frames[first:first + FRAMES_PER_BATCH]
        start_rows, nibbles = _search_frames(batch)
        encoded_batch = encoded[first:first + len(batch)]
        encoded_batch[:, 0:4] = batch[:, 0:2].astype("<i2").view(np.uint8)
        encoded_batch[:, 4] = start_rows
        encoded_batch[:, 5:] = nibbles[:, 0::2] | (nibbles[:, 1::2] << 4)
    return encoded


def pcm_to_ptadpcm_wem(samples, sample_rate):
    channels = samples.shape[1]
    if channels not in CHANNEL_CONFIGS:
        raise ValueError(f"{channels} channels: PTADPCM WEMs are written in mono and stereo only")
    data_chunk = np.stack([_channel_frames(samples[:, channel]) for channel in range(channels)], axis=1).tobytes()
    block_align = FRAME_SIZE * channels
    fmt_chunk = struct.pack(_FMT_FORMAT, PTADPCM_FORMAT_TAG, channels, sample_rate, sample_rate * block_align // SAMPLES_PER_FRAME,
                            block_align, _BITS_PER_SAMPLE, _FMT_EXTRA_SIZE, 0, CHANNEL_CONFIGS[channels])
    # A 4-byte JUNK chunk starts the frames at byte 64, as in nearly every PTADPCM WEM of the games.
    body = (b"WAVE" + b"fmt " + struct.pack("<I", len(fmt_chunk)) + fmt_chunk + b"JUNK" + struct.pack("<I", 4) + bytes(4)
            + b"data" + struct.pack("<I", len(data_chunk)) + data_chunk)
    return b"RIFF" + struct.pack("<I", len(body)) + body
