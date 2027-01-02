"""Structure of Zstandard data. Needs no ``zstandard`` package, so that the DuckDB engine can use it too."""

from __future__ import annotations

from typing import IO

_FRAME_MAGIC = 0xFD2FB528
_SKIPPABLE_MAGIC = 0x184D2A50  # the last four bits are free


class ZstdFrameTracker:
    """Source of a ``zstandard`` reader that knows if the data read so far ends with a whole frame.

    ``ZstdDecompressionReader`` takes the end of its source for the end of the data, also inside a
    frame. ``ZstdDecompressor.decompressobj()`` has ``eof``, but returns everything that its input
    expands to at once, which for repetitive data is the whole file. So this follows the frame and
    block headers (RFC 8878, section 3.1) in the compressed bytes that the reader asks for.
    """

    def __init__(self, source: IO[bytes]) -> None:
        self._source = source
        self._skip = 0  # bytes before the next header that are not read yet
        self._rest = b""  # start of a header that is not read completely
        self._in_frame = False
        self._checksum_size = 0
        self._unknown = False

    @property
    def truncated(self) -> bool:
        """Whether the data read so far ends inside a frame."""
        return not self._unknown and bool(self._in_frame or self._skip or self._rest)

    def read(self, size: int = -1) -> bytes:
        """Read from the source."""
        data = self._source.read(size)
        if data and not self._unknown:
            self._follow(self._rest + data)
        return data

    def _follow(self, data: bytes) -> None:
        pos, end = self._skip, len(data)
        while pos < end:
            if self._in_frame:
                pos = self._follow_blocks(data, pos, end)
                if self._in_frame:
                    break
            elif end - pos < 8:  # every frame is longer than this or, if skippable, has an 8-byte header
                break
            else:
                pos += self._frame_header_size(data[pos : pos + 8])
                if self._unknown:
                    return
        self._rest = data[pos:]
        self._skip = max(pos - end, 0)

    def _frame_header_size(self, header: bytes) -> int:
        """Size of the header at the start of a frame; for a skippable frame, of the whole frame."""
        magic = int.from_bytes(header[:4], "little")
        if magic & ~0xF == _SKIPPABLE_MAGIC:
            return 8 + int.from_bytes(header[4:], "little")
        if magic != _FRAME_MAGIC:
            self._unknown = True  # the decompressor reports it
            return 0
        descriptor = header[4]
        single_segment = descriptor >> 5 & 1
        self._in_frame = True
        self._checksum_size = descriptor & 4
        window_size = 1 - single_segment
        dictionary_size = (0, 1, 2, 4)[descriptor & 3]
        content_size = (single_segment, 2, 4, 8)[descriptor >> 6]
        return 5 + window_size + dictionary_size + content_size

    def _follow_blocks(self, data: bytes, pos: int, end: int) -> int:
        """Position after the last block, or of the first block header that is not in ``data``."""
        while pos + 3 <= end:
            header = data[pos] | data[pos + 1] << 8 | data[pos + 2] << 16
            # A block of type 1 repeats one byte; its size is the decompressed one.
            pos += 4 if header & 6 == 2 else 3 + (header >> 3)
            if header & 1:
                self._in_frame = False
                return pos + self._checksum_size
        return pos
