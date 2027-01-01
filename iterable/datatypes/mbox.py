from __future__ import annotations

import email
import mailbox
import typing
from email.utils import parsedate_to_datetime
from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import WriteError
from ..types import Row

# Headers that are written; the keys of a record are compared in lower case.
_HEADERS = {
    "from",
    "to",
    "cc",
    "bcc",
    "subject",
    "date",
    "message-id",
    "in-reply-to",
    "references",
    "reply-to",
    "sender",
}


class MBOXIterable(BaseFileIterable):
    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        encoding: str = "utf8",
        options: dict[str, Any] | None = None,
    ):
        if options is None:
            options = {}
        super().__init__(filename, stream, codec=codec, binary=False, mode=mode, encoding=encoding, options=options)
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0
        if self.mode == "r":
            # MBOX format requires file path, not stream
            if self.filename is None:
                raise ValueError("MBOX format requires filename, not stream")

            self.mbox = mailbox.mbox(self.filename)
            self.iterator = iter(self.mbox)
        else:
            if self.filename is None:
                raise WriteError(
                    "MBOX format requires filename for writing",
                    filename=None,
                    error_code="RESOURCE_REQUIREMENT_NOT_MET",
                )
            self.mbox = None

    @staticmethod
    def id() -> str:
        return "mbox"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def _email_to_dict(self, msg: email.message.Message) -> dict:
        """Convert email message to dictionary"""
        result = {}

        # Basic headers
        for header in [
            "From",
            "To",
            "Cc",
            "Bcc",
            "Subject",
            "Date",
            "Message-ID",
            "In-Reply-To",
            "References",
            "Reply-To",
            "Sender",
        ]:
            value = msg.get(header)
            if value:
                result[header.lower()] = value

        # Parse date
        if "date" in result:
            try:
                result["date_parsed"] = parsedate_to_datetime(result["date"]).isoformat()
            except Exception:
                pass

        # Body content
        if msg.is_multipart():
            parts = []
            for part in msg.walk():
                if part.get_content_maintype() == "text":
                    parts.append(
                        {
                            "content_type": part.get_content_type(),
                            "content": part.get_payload(decode=True).decode("utf-8", errors="ignore"),
                        }
                    )
            result["body"] = parts
            result["body_text"] = "\n\n".join([p["content"] for p in parts])
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                try:
                    result["body"] = payload.decode("utf-8", errors="ignore")
                except Exception:
                    result["body"] = str(payload)
            result["body_text"] = result.get("body", "")

        # All headers
        result["headers"] = dict(msg.items())

        # Attachments info
        attachments = []
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_disposition() == "attachment":
                    attachments.append(
                        {
                            "filename": part.get_filename(),
                            "content_type": part.get_content_type(),
                            "size": len(part.get_payload(decode=True) or b""),
                        }
                    )
        if attachments:
            result["attachments"] = attachments

        return result

    def read(self, skip_empty: bool = True) -> dict:
        """Read single MBOX record"""
        msg = next(self.iterator)
        self.pos += 1
        return self._email_to_dict(msg)

    def write(self, record: Row) -> None:
        """Write single MBOX record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        msg = email.message.EmailMessage()

        used = False
        for key, value in record.items():
            if key.lower() in _HEADERS:
                used = True
                if value is not None:
                    msg[key] = str(value)
            elif key in ("body", "body_text"):
                used = True
                if value is not None:
                    msg.set_content(str(value))
        if not used:
            raise WriteError(
                f"MBOX messages need a 'body' or a header such as 'from' or 'subject', "
                f"got a record with the keys {list(record)}",
                filename=self.filename,
                error_code="INVALID_VALUE",
            )

        if self.mbox is None:
            # ``mailbox`` opens the path itself and adds to what it finds there.
            self._commit_output()
            self.mbox = mailbox.mbox(self.filename, create=True)
        self.mbox.add(msg)
        self.mbox.flush()

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk MBOX records"""
        for record in records:
            self.write(record)

    def close(self):
        """Close MBOX file"""
        if getattr(self, "mbox", None) is not None:
            self.mbox.close()
        super().close()
