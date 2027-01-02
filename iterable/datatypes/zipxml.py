from __future__ import annotations

import zipfile
from collections.abc import Iterator
from typing import Any

from ..exceptions import FormatParseError
from ..helpers.xmlsec import iterparse_for_reader
from .xml import etree_to_dict
from .zipped import ZIPSourceWrapper


class ZIPXMLSource(ZIPSourceWrapper):
    def __init__(
        self,
        filename: str | None = None,
        tagname: str | None = None,
        prefix_strip: bool = True,
        mode: str = "r",
        options: dict | None = None,
        **kwargs,
    ):
        # Standard factory path (open_iterable) passes tagname/prefix_strip via options
        options = options or {}
        tagname = tagname if tagname is not None else options.get("tagname")
        prefix_strip = options.get("prefix_strip", prefix_strip)
        if filename is None:
            raise ValueError("ZIPXMLSource requires a filename")
        super().__init__(filename, mode=mode, options=options)
        self.tagname = tagname
        self.prefix_strip = prefix_strip
        self.reader = self._element_reader()

    @staticmethod
    def id() -> str:
        return "zip-xml"

    def reset(self) -> None:
        """Reset to the first file and recreate the XML reader."""
        super().reset()
        self.reader = self._element_reader()

    def _element_reader(self) -> Iterator[Any] | None:
        """Elements of the current file."""
        if self.current_file is None:
            return None
        return iterparse_for_reader(self, self.current_file, entry=self.filenames[self.filenum])

    def is_flat(self) -> bool:
        return False

    @staticmethod
    def has_tables() -> bool:
        """Indicates if this format supports multiple tables/files."""
        return True

    def list_tables(self, filename: str | None = None) -> list[str] | None:
        """List available XML filenames in the ZIP archive.

        Can be called as:
        - Instance method: `iterable.list_tables()` - reuses open ZIP if available
        - With filename: `iterable.list_tables(filename)` - opens ZIP temporarily

        Args:
            filename: Optional filename. If None, uses instance's filename.

        Returns:
            list[str]: List of XML filenames within the ZIP archive, or empty list if no XML files.
        """
        target_filename = filename if filename is not None else self.filename
        if target_filename is None:
            # Try to use open ZIP if available (from ZIPSourceWrapper parent)
            if hasattr(self, "fobj") and self.fobj is not None:
                try:
                    xml_files = [name for name in self.fobj.namelist() if name.lower().endswith(".xml")]
                    return sorted(xml_files) if xml_files else []
                except (AttributeError, OSError):
                    return None
            return None

        # Open ZIP and list XML files
        try:
            with zipfile.ZipFile(target_filename, "r") as zf:
                xml_files = [name for name in zf.namelist() if name.lower().endswith(".xml")]
                return sorted(xml_files) if xml_files else []
        except Exception:
            return None

    def iterfile(self) -> bool:
        res = super().iterfile()
        if res and self.current_file is not None:
            self.reader = self._element_reader()
        return res

    def read_single(self) -> dict:
        """Read single XML record"""
        if not self.tagname:
            # Not subject to ``on_error``: no record can be read without it.
            raise FormatParseError(
                format_id=self.id(),
                message="tagname parameter is required: the name of the element that holds one record, "
                "for example ZIPXMLSource(filename, tagname='item')",
                filename=self.filename,
            )
        row = None
        while not row:
            elem = next(self.reader)
            shorttag = elem.tag.rsplit("}", 1)[-1]
            if shorttag == self.tagname:
                if self.prefix_strip:
                    row = etree_to_dict(elem, self.prefix_strip)
                else:
                    row = etree_to_dict(elem)
        self.filepos += 1
        self.globalpos += 1
        return row[self.tagname]
