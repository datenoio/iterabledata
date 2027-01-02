from __future__ import annotations

import io
import typing

try:
    import ezdxf
    from ezdxf.filemanagement import dxf_stream_info

    HAS_EZDXF = True
except ImportError:
    HAS_EZDXF = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import FormatParseError, ReadError, WriteNotSupportedError
from ..helpers.streams import stream_path


def _dxf_line(entity, entity_dict):
    entity_dict["start"] = tuple(entity.dxf.start) if hasattr(entity.dxf, "start") else None
    entity_dict["end"] = tuple(entity.dxf.end) if hasattr(entity.dxf, "end") else None


def _dxf_circle(entity, entity_dict):
    entity_dict["center"] = tuple(entity.dxf.center) if hasattr(entity.dxf, "center") else None
    entity_dict["radius"] = entity.dxf.radius if hasattr(entity.dxf, "radius") else None


def _dxf_arc(entity, entity_dict):
    entity_dict["center"] = tuple(entity.dxf.center) if hasattr(entity.dxf, "center") else None
    entity_dict["radius"] = entity.dxf.radius if hasattr(entity.dxf, "radius") else None
    entity_dict["start_angle"] = entity.dxf.start_angle if hasattr(entity.dxf, "start_angle") else None
    entity_dict["end_angle"] = entity.dxf.end_angle if hasattr(entity.dxf, "end_angle") else None


def _dxf_point(entity, entity_dict):
    entity_dict["location"] = tuple(entity.dxf.location) if hasattr(entity.dxf, "location") else None


def _dxf_text(entity, entity_dict):
    entity_dict["text"] = entity.dxf.text if hasattr(entity.dxf, "text") else None
    entity_dict["insert"] = tuple(entity.dxf.insert) if hasattr(entity.dxf, "insert") else None
    entity_dict["height"] = entity.dxf.height if hasattr(entity.dxf, "height") else None


def _dxf_lwpolyline(entity, entity_dict):
    # Lightweight polyline
    try:
        entity_dict["points"] = [tuple(p) for p in entity.get_points("xy")]
        entity_dict["closed"] = entity.closed
    except Exception:
        entity_dict["points"] = None


def _dxf_polyline(entity, entity_dict):
    try:
        entity_dict["points"] = [tuple(v.dxf.location) for v in entity.vertices]
        entity_dict["closed"] = entity.is_closed
    except Exception:
        entity_dict["points"] = None


def _dxf_extract_geometry(entity, entity_dict):
    """Extract geometry attributes based on the DXF entity type."""
    dxftype = entity.dxftype()
    if dxftype == "LINE":
        _dxf_line(entity, entity_dict)
    elif dxftype == "CIRCLE":
        _dxf_circle(entity, entity_dict)
    elif dxftype == "ARC":
        _dxf_arc(entity, entity_dict)
    elif dxftype == "POINT":
        _dxf_point(entity, entity_dict)
    elif dxftype == "TEXT":
        _dxf_text(entity, entity_dict)
    elif dxftype == "LWPOLYLINE":
        _dxf_lwpolyline(entity, entity_dict)
    elif dxftype == "POLYLINE":
        _dxf_polyline(entity, entity_dict)


def _read_dxf_stream(stream: typing.IO[Any]) -> Any:
    """Read a text DXF document from a stream, with the encoding that the document names."""
    if isinstance(stream, io.TextIOBase):
        return ezdxf.read(stream)
    data = stream.read()
    info = dxf_stream_info(io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", errors="ignore"))
    return ezdxf.read(io.TextIOWrapper(io.BytesIO(data), encoding=info.encoding, errors="surrogateescape"))


class DXFIterable(BaseFileIterable):
    datamode = "binary"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        options: dict[str, Any] | None = None,
    ):
        if options is None:
            options = {}
        if not HAS_EZDXF:
            raise ImportError("DXF support requires 'ezdxf' package")

        self.options = options
        super().__init__(filename, stream, codec=codec, binary=True, mode=mode, options=options)
        self.reset()

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0
        if self.mode == "r":
            path = self.filename or stream_path(self.fobj)
            if path:
                try:
                    self.doc = ezdxf.readfile(path)
                except Exception as e:
                    raise FormatParseError(
                        format_id="dxf",
                        message=f"Failed to read DXF file: {e}",
                        filename=path,
                    ) from e
            else:
                try:
                    self.doc = _read_dxf_stream(self.fobj)
                except Exception as e:
                    raise ReadError(
                        message=f"Failed to read DXF from stream: {e}",
                        filename=self.filename,
                    ) from e

            self.iterator = self.__iterator()
        else:
            raise WriteNotSupportedError("dxf", "DXF writing is not yet implemented")

    def __iterator(self):
        """Iterator for reading DXF entities"""
        # Iterate through all entities in modelspace
        msp = self.doc.modelspace()

        for entity in msp:
            entity_dict = {
                "dxftype": entity.dxftype(),
                "layer": entity.dxf.layer if hasattr(entity.dxf, "layer") else None,
                "color": entity.dxf.color if hasattr(entity.dxf, "color") else None,
            }

            _dxf_extract_geometry(entity, entity_dict)

            # Add handle for reference
            if hasattr(entity.dxf, "handle"):
                entity_dict["handle"] = entity.dxf.handle

            yield entity_dict

    @staticmethod
    def id() -> str:
        return "dxf"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    @staticmethod
    def has_totals() -> bool:
        return True

    def totals(self):
        if hasattr(self, "doc"):
            try:
                msp = self.doc.modelspace()
                return len(list(msp))
            except Exception:
                return 0
        return 0

    def read(self, skip_empty: bool = True) -> dict:
        entity = next(self.iterator)
        self.pos += 1
        return entity
