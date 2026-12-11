"""Parse the multipart stream directly into private blobs on the library volume."""

import errno
import json
import os
from collections import defaultdict
from contextlib import suppress
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import BinaryIO
from uuid import uuid4

from python_multipart import MultipartParser
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header
from starlette.requests import ClientDisconnect, Request

from app.api.errors import AppError
from app.importers.sources import validate_relative_path
from app.storage.atomic import fsync_directory_best_effort, run_file_io
from app.storage.disk_space import DiskSpaceLowError

MAX_CHUNK_FILES = 100
_FIELD_LIMIT = 8192
_IO_CHUNK = 1024 * 1024
_FIELD_NAMES = {"relative_paths", "last_modified_ms"}


@dataclass
class UploadedBlob:
    blob_name: str
    rel_path: str
    file_size_bytes: int = 0
    last_modified_ms: int | None = None


def _invalid(message: str = "Invalid multipart upload") -> AppError:
    return AppError(422, "INVALID_MULTIPART", message)


def _too_large(message: str) -> AppError:
    return AppError(413, "IMPORT_UPLOAD_LIMIT", message)


class UploadStream:
    def __init__(
        self,
        directory_fd: int,
        *,
        sequence: int,
        file_limit: int,
        byte_limit: int,
        site_byte_limit: int,
        max_file_bytes: int,
    ):
        self.directory_fd = directory_fd
        self.sequence = sequence
        self.file_limit = min(MAX_CHUNK_FILES, file_limit)
        self.byte_limit = byte_limit
        self.site_byte_limit = site_byte_limit
        self.max_file_bytes = max_file_bytes
        self.blobs: list[UploadedBlob] = []
        self.bytes_written = 0
        self.finished = False
        self._fields: dict[str, list[str]] = defaultdict(list)
        self._part_count = 0
        self._stream: BinaryIO | None = None
        self._headers: dict[bytes, bytes] = {}
        self._header_field = bytearray()
        self._header_value = bytearray()
        self._header_bytes = 0
        self._field_data = bytearray()
        self._part_name = ""

    def _begin(self) -> None:
        self._part_count += 1
        if self._part_count > MAX_CHUNK_FILES * 3:
            raise _too_large("Too many multipart parts")
        self._headers.clear()
        self._header_field.clear()
        self._header_value.clear()
        self._header_bytes = 0
        self._field_data.clear()
        self._part_name = ""

    def _header_bytes_into(self, buffer: bytearray, data: bytes, start: int, end: int) -> None:
        self._header_bytes += end - start
        if self._header_bytes > _FIELD_LIMIT:
            raise _too_large("Multipart headers exceed 8 KiB")
        buffer.extend(data[start:end])

    def _field(self, data: bytes, start: int, end: int) -> None:
        self._header_bytes_into(self._header_field, data, start, end)

    def _value(self, data: bytes, start: int, end: int) -> None:
        self._header_bytes_into(self._header_value, data, start, end)

    def _header(self) -> None:
        self._header_bytes += 4
        if self._header_bytes > _FIELD_LIMIT:
            raise _too_large("Multipart headers exceed 8 KiB")
        key = bytes(self._header_field).lower()
        if key in self._headers:
            raise _invalid()
        self._headers[key] = bytes(self._header_value)
        self._header_field.clear()
        self._header_value.clear()

    def _open_part(self) -> None:
        disposition, options = parse_options_header(self._headers.get(b"content-disposition", b""))
        if disposition != b"form-data":
            raise _invalid()
        name = options.get(b"name", b"").decode("ascii")
        filename = options.get(b"filename")
        if filename is None:
            if name not in _FIELD_NAMES or len(self._fields[name]) >= MAX_CHUNK_FILES:
                raise _invalid("Unexpected upload field")
            self._part_name = name
            return
        if name not in {"files", "file"} or not filename:
            raise _invalid("Unexpected upload file field")
        if len(self.blobs) >= self.file_limit:
            raise _too_large("Upload file count limit exceeded")
        # The filename is only a display name or a fallback logical path. Blob paths
        # are generated independently of request data.
        suggested = filename.decode("utf-8")
        if PureWindowsPath(suggested).drive or "\\" in suggested or suggested.startswith("/"):
            raise _invalid("Invalid upload filename")
        blob = f"{self.sequence + len(self.blobs) + 1:06d}_{uuid4().hex[:12]}.blob"
        descriptor = os.open(
            blob,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            mode=0o600,
            dir_fd=self.directory_fd,
        )
        self.blobs.append(UploadedBlob(blob, suggested))
        try:
            self._stream = os.fdopen(descriptor, "wb")
        except BaseException:
            with suppress(OSError):
                os.close(descriptor)
            raise

    def _data(self, data: bytes, start: int, end: int) -> None:
        count = end - start
        if self._stream is None:
            if len(self._field_data) + count > _FIELD_LIMIT:
                raise _too_large("Multipart field exceeds 8 KiB")
            self._field_data.extend(data[start:end])
            return
        file = self.blobs[-1]
        if file.file_size_bytes + count > self.max_file_bytes:
            raise _too_large("Upload file size limit exceeded")
        if self.bytes_written + count > self.byte_limit:
            raise _too_large("Upload batch size limit exceeded")
        if self.bytes_written + count > self.site_byte_limit:
            raise _too_large("Site import staging quota exceeded")
        self._stream.write(data[start:end])
        file.file_size_bytes += count
        self.bytes_written += count

    def _end_part(self) -> None:
        if self._stream is not None:
            with self._stream as stream:
                stream.flush()
                os.fsync(stream.fileno())
            self._stream = None
        elif self._part_name:
            self._fields[self._part_name].append(self._field_data.decode("utf-8"))

    def _end(self) -> None:
        self.finished = True

    def _vectors(self, name: str) -> list:
        values = self._fields.get(name, [])
        if len(values) == 1 and values[0].lstrip().startswith("["):
            parsed = json.loads(values[0])
            if not isinstance(parsed, list):
                raise _invalid("Invalid multipart field")
            return parsed
        return values

    def _validate_records(self) -> None:
        if not self.finished or not self.blobs:
            raise _invalid("Upload must include at least one complete file")
        paths = self._vectors("relative_paths")
        stamps = self._vectors("last_modified_ms")
        if (
            "relative_paths" in self._fields and len(paths) != len(self.blobs)
            or stamps and len(stamps) != len(self.blobs)
        ):
            raise _invalid("Upload metadata must line up with its files")
        seen = set()
        for index, file in enumerate(self.blobs):
            path = paths[index] if paths else file.rel_path
            if not isinstance(path, str):
                raise _invalid("Invalid upload relative path")
            file.rel_path = validate_relative_path(path)
            if file.rel_path in seen:
                raise AppError(
                    409, "DUPLICATE_RELATIVE_PATH", "Relative file path already uploaded"
                )
            seen.add(file.rel_path)
            if stamps and stamps[index] not in (None, ""):
                value = stamps[index]
                if (
                    type(value) is str
                    and value.isascii()
                    and value.isdecimal()
                    and len(value) <= 19
                ):
                    value = int(value)
                if type(value) is not int or not 0 <= value < 2**63:
                    raise _invalid("Invalid last_modified_ms value")
                file.last_modified_ms = value
        fsync_directory_best_effort(self.directory_fd)

    async def consume(self, request: Request, check_space, canceled) -> list[UploadedBlob]:
        content_type, options = parse_options_header(request.headers.get("content-type", ""))
        boundary = options.get(b"boundary", b"")
        if (
            content_type != b"multipart/form-data"
            or not (1 <= len(boundary) <= 70)
            or any(char < 32 or char >= 127 for char in boundary)
        ):
            raise _invalid("A multipart/form-data upload is required")
        parser = MultipartParser(
            boundary,
            {
                "on_part_begin": self._begin,
                "on_header_field": self._field,
                "on_header_value": self._value,
                "on_header_end": self._header,
                "on_headers_finished": self._open_part,
                "on_part_data": self._data,
                "on_part_end": self._end_part,
                "on_end": self._end,
            },
        )
        overhead = _FIELD_LIMIT * MAX_CHUNK_FILES * 6
        body_bytes = 0
        try:
            async for chunk in request.stream():
                body_bytes += len(chunk)
                if body_bytes > min(self.byte_limit, self.site_byte_limit) + overhead:
                    raise _too_large("Multipart request exceeds remaining staging quota")
                for offset in range(0, len(chunk), _IO_CHUNK):
                    if canceled():
                        raise AppError(409, "IMPORT_CANCELED", "Upload batch was canceled")
                    block = chunk[offset : offset + _IO_CHUNK]
                    await check_space(min(len(block), max(self.byte_limit - self.bytes_written, 0)))
                    await run_file_io(parser.write, block)
            await run_file_io(parser.finalize)
            await run_file_io(self._validate_records)
            return self.blobs
        except (MultipartParseError, UnicodeError, ValueError, RecursionError, ClientDisconnect):
            raise _invalid() from None
        except DiskSpaceLowError:
            raise AppError(507, "DISK_SPACE_LOW", "Insufficient staging space") from None
        except OSError as exc:
            if exc.errno in {errno.ENOSPC, errno.EDQUOT}:
                raise AppError(507, "DISK_SPACE_LOW", "Insufficient staging space") from None
            raise

    def discard(self) -> None:
        if self._stream is not None:
            with suppress(OSError):
                self._stream.close()
            self._stream = None
        for blob in self.blobs:
            with suppress(FileNotFoundError):
                os.unlink(blob.blob_name, dir_fd=self.directory_fd)
