#
# Copyright The NOMAD Authors.
#
# This file is part of NOMAD. See https://nomad-lab.eu for further info.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

from __future__ import annotations

import os.path
from tempfile import TemporaryFile
from typing import TYPE_CHECKING, cast

from upath import UPath

from .codec import LazyCodec, acquire_codec
from .config import (
    BufferWriterType,
    config,
    decrement_gc_counter,
    get_tmp_dir,
    increment_gc_counter,
    max_magic_len,
)
from .toc import TOC

if TYPE_CHECKING:
    from collections.abc import Generator
    from typing import Literal

    from .config import BufferReader, BufferWriter, FileSystem


def _copy_obj(source, dest, seek: bool = False):
    source.seek(0)
    while chunk := source.read(config.write_buffer_size):
        dest.write(chunk)
    if seek:
        dest.seek(0)


def _upsert(source: BufferReader, target: str, fs: FileSystem | None):
    if fs:
        with fs.open(target, 'wb', config.write_buffer_size) as remote:
            _copy_obj(source, remote)


class LazyBuffer:
    def __init__(
        self,
        buffer_or_path: str | UPath | BufferWriter,
        packer: type[LazyCodec] | LazyCodec | None,
        fs: FileSystem | None,
    ):
        self._buffer_or_path: str | UPath | BufferWriter = buffer_or_path
        self._packer: LazyCodec = acquire_codec(packer)
        self._fs: FileSystem | None = fs or config.fs

        self._buffer: BufferWriter = None  # type: ignore
        self._header_start: int = 0
        self._file_start: int = 0
        self._unseekable_upath: bool = False

    def _finalize(self, toc: dict):
        toc_start: int = self._buffer.tell() - self._file_start
        self._buffer.write(packed_toc := self._packer.encode(toc))
        self._buffer.seek(self._header_start)
        if self._packer.protocol == 'cbor':
            self._buffer.write(self._packer.encode(toc_start).ljust(10, b'\0'))
            self._buffer.write(self._packer.encode(len(packed_toc)).ljust(10, b'\0'))
        else:
            self._buffer.write(self._packer.encode(toc_start).rjust(10, b'\0'))
            self._buffer.write(self._packer.encode(len(packed_toc)).rjust(10, b'\0'))

    def cleanup(self):
        if isinstance(self._buffer_or_path, str):
            _upsert(self._buffer, self._buffer_or_path, self._fs)
            self._buffer.close()
        elif isinstance(self._buffer_or_path, UPath):
            if self._unseekable_upath:
                _upsert(
                    self._buffer, self._buffer_or_path.path, self._buffer_or_path.fs
                )
            self._buffer.close()


# Format identifier written by default at the start of every new archive.
ARCHIVE_MAGIC: bytes = b'nomad-archive-v3'.rjust(max_magic_len, b'\0')

# Format identifier of archives written by the original msglc library.
# FROZEN: NOMAD v3 archives written before nomad-ext start with these bytes. It must
# not change, otherwise existing archives can no longer be recognised. Write it with
# `configure(magic=LEGACY_ARCHIVE_MAGIC)` when older readers must still read the result.
LEGACY_ARCHIVE_MAGIC: bytes = b'msglc-2024'.rjust(max_magic_len, b'\0')

# Every magic that identifies an archive in this format. All of them must have the same
# length, because the header and the TOC offsets follow the magic.
SUPPORTED_MAGICS: tuple[bytes, ...] = (ARCHIVE_MAGIC, LEGACY_ARCHIVE_MAGIC)

if len({len(magic) for magic in SUPPORTED_MAGICS}) != 1:  # pragma: no cover
    raise RuntimeError('All supported archive magics must have the same length.')


def is_archive_magic(magic: bytes) -> bool:
    """
    Return whether `magic` is one of the `SUPPORTED_MAGICS`.

    `magic` must be exactly the first `max_magic_len` (30) bytes of a file. Longer or
    shorter input returns `False`. A magic set through `configure(magic=...)` counts
    only if it is one of the supported magics.
    """
    return magic in SUPPORTED_MAGICS


def _temporary_file():
    return TemporaryFile(dir=get_tmp_dir())


class LazyWriter(LazyBuffer):
    magic: bytes = ARCHIVE_MAGIC

    @classmethod
    def magic_len(cls) -> int:
        return len(cls.magic)

    @classmethod
    def set_magic(cls, magic: bytes):
        cls.magic = magic.rjust(max_magic_len, b'\0')

    def __init__(
        self,
        buffer_or_path: str | UPath | BufferWriter,
        *,
        packer: type[LazyCodec] | LazyCodec | None = None,
        fs: FileSystem | None = None,
        toc_cls: type[TOC] | None = None,
    ):
        """
        It is possible to provide a custom packer object to be used for packing the object.
        However, this packer must be implement `encode` and `decode` methods.

        The `buffer_or_path` can be
        1. a plain `str` pointing to a file on local filesystem, or a file on target filesystem if `fs` is provided,
        2. a `UPath` object that points to a file on supported filesystem (either local or remote),
        3. a `IO` object that has `.tell()`, `.seek()`, `.write()` methods, this object must have random write access.

        It is possible to provide a customized TOC packer via the `toc_cls` parameter to customize how TOC is generated.
        It will be initialized with two keyword arguments: `packer=self._packer, buffer=self._buffer`
        where `packer` is the packer object to be used for encoding `msgpack` data and
        `buffer` is a file-like `IO` object where serialized data will be written to.
        It needs to have a public method `def pack(self, obj) -> dict: ...` that will be called by the writer.
        See the implementation of `TOC` class for further details.

        Warning:
        Some of backend filesystems only supports sequential write rather than random write thus not all filesystems
        supported by `UPath` can be used.
        One must always check if the target filesystem supports random write access.
        If not, the most generic approach is to provide a plain string for `buffer_or_path` and explicitly assign a `fs` object.
        In this case, a local cache will be used to temporarily handle the serialization and the binary blob
        will be uploaded to the remote once everything is processed.

        :param buffer_or_path: target buffer or file path
        :param packer: packer object to be used for packing the object
        :param fs: `FileSystem` object to be used for storing
        :param toc_cls: a `TOC` packer class
        """
        super().__init__(buffer_or_path, packer, fs)

        self._toc_packer: TOC = None  # type: ignore
        self._toc_cls = toc_cls or TOC
        self._no_more_writes: bool = False

    def __enter__(self):
        if isinstance(self._buffer_or_path, str):
            if self._fs:
                # we need to seek to the beginning and overwrite the header
                # however, s3 does not allow seek in write mode
                # thus use a local temp file as cache
                self._buffer = _temporary_file()
            else:
                self._buffer = open(
                    self._buffer_or_path, 'wb', config.write_buffer_size
                )
        elif isinstance(self._buffer_or_path, UPath):
            self._buffer = self._buffer_or_path.open('wb', config.write_buffer_size)
            if not self._buffer.seekable():
                self._unseekable_upath = True
                self._buffer.close()
                self._buffer = _temporary_file()
        elif isinstance(self._buffer_or_path, BufferWriterType):
            self._buffer = self._buffer_or_path
        else:
            raise ValueError('Expecting a buffer or path.')

        self._buffer.write(self.magic)
        self._header_start = self._buffer.tell()
        self._buffer.write(b'\0' * 20)
        self._file_start = self._buffer.tell()

        self._toc_packer = self._toc_cls(packer=self._packer, buffer=self._buffer)

        increment_gc_counter()

        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        decrement_gc_counter()

        self.cleanup()

    def write(self, obj) -> None:
        """
        This function is used to write the object to the file.

        Only one write is allowed. The function raises a `ValueError` if it is called more than once.

        :param obj: the object to be written to the file
        :raise ValueError: if the function is called more than once
        :return: None
        """
        if self._no_more_writes:
            raise ValueError('No more writes allowed.')

        self._no_more_writes = True

        self._finalize(self._toc_packer.pack(obj))


class LazyCombiner(LazyBuffer):
    def __init__(
        self,
        buffer_or_path: str | UPath | BufferWriter,
        *,
        mode: Literal['a', 'w'] = 'w',
        packer: type[LazyCodec] | LazyCodec | None = None,
        fs: FileSystem | None = None,
    ):
        """
        The mode resembles typical mode designations and implies the same meaning.
        If the mode is 'w', the file is overwritten.
        If the mode is 'a', the file is appended.

        :param buffer_or_path: target buffer or file path
        :param mode: mode of operation, 'w' for write and 'a' for append
        :param packer: packer object to be used for packing the object
        :param fs: `FileSystem` object to be used for storing
        """
        if mode not in ('a', 'w'):
            raise ValueError(f"Invalid mode: {mode!r}, expected 'a' or 'w'.")

        super().__init__(buffer_or_path, packer, fs)

        self._mode: str = mode

        self._toc: dict | list = None  # type: ignore

    def __enter__(self):
        if isinstance(self._buffer_or_path, str):
            # we do not use a unified interface via `LocalFileSystem`
            # because for local storage we can skip the cache file
            if self._fs:
                self._buffer = _temporary_file()
                if self._mode == 'a' and self._fs.exists(self._buffer_or_path):
                    with self._fs.open(self._buffer_or_path, 'rb') as s3_file:
                        _copy_obj(s3_file, self._buffer, True)
            else:
                mode: Literal['wb', 'r+b'] = (
                    'wb'
                    if not os.path.exists(self._buffer_or_path) or self._mode == 'w'
                    else 'r+b'
                )
                self._buffer = open(
                    self._buffer_or_path, mode, config.write_buffer_size
                )
        elif isinstance(self._buffer_or_path, UPath):
            # stays None if the path cannot be opened seekable in this mode
            upath_buffer: BufferWriter | None = None
            try:
                # `UPath.open` is typed as binary only for 'rb', 'wb' and 'ab'
                upath_buffer = cast(
                    'BufferWriter',
                    self._buffer_or_path.open(
                        'wb'
                        if not self._buffer_or_path.exists() or self._mode == 'w'
                        else 'r+b',
                        config.write_buffer_size,
                    ),
                )
                if not upath_buffer.seekable():
                    upath_buffer.close()
                    upath_buffer = None
            except NotImplementedError:
                pass

            if upath_buffer is not None:
                self._buffer = upath_buffer
            else:
                self._unseekable_upath = True
                self._buffer = _temporary_file()
                if self._mode == 'a' and self._buffer_or_path.exists():
                    with self._buffer_or_path.open(
                        'rb', config.read_buffer_size
                    ) as source:
                        _copy_obj(source, self._buffer, True)
        elif isinstance(self._buffer_or_path, BufferWriterType):
            self._buffer = self._buffer_or_path
            if self._mode == 'a':
                # need to read the header anyway
                self._buffer.seek(0)
        else:
            raise ValueError('Expecting a buffer or path.')

        if self._mode == 'w':
            self._buffer.write(LazyWriter.magic)
            self._header_start = self._buffer.tell()
            self._buffer.write(b'\0' * 20)
            self._file_start = self._buffer.tell()
        else:
            sep_a, sep_b, sep_c = (
                LazyWriter.magic_len(),
                LazyWriter.magic_len() + 10,
                LazyWriter.magic_len() + 20,
            )

            ini_position: int = self._buffer.tell()
            header: bytes = self._buffer.read(sep_c)  # ty: ignore[too-many-positional-arguments]

            def _raise_invalid(msg: str):
                self._buffer.seek(ini_position)
                raise ValueError(msg)

            if not config.check_compatibility(header[:sep_a]):
                _raise_invalid(
                    'Invalid file format, cannot append to the current file.'
                )

            toc_start: int = self._packer.decode(header[sep_a:sep_b].lstrip(b'\0'))
            toc_size: int = self._packer.decode(header[sep_b:sep_c].lstrip(b'\0'))

            self._buffer.seek(ini_position + sep_c + toc_start)
            self._toc = self._packer.decode(self._buffer.read(toc_size)).get('t', None)  # ty: ignore[too-many-positional-arguments]

            if isinstance(self._toc, list):
                if any(not isinstance(i, int) for i in self._toc):
                    _raise_invalid('The given file is not a valid combined file.')
            elif isinstance(self._toc, dict):
                if any(not isinstance(i, int) for i in self._toc.values()):
                    _raise_invalid('The given file is not a valid combined file.')
            else:
                _raise_invalid('The given file is not a valid combined file.')

            self._header_start = ini_position + sep_a
            self._file_start = ini_position + sep_c
            self._buffer.seek(ini_position + sep_c + toc_start)

        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._finalize({'t': self._toc})

        self.cleanup()

    def write(self, obj: Generator, name: str | None = None) -> None:
        """
        Write the object to the file.

        :param obj: the object to be written to the file, the generator shall yield data
        :param name: a name to be assigned to the object, only required when combining in dict mode
        """
        if self._toc is None:
            self._toc = [] if name is None else {}

        if name is None:
            if not isinstance(self._toc, list):
                raise ValueError('Need a name when combining in dict mode.')
        else:
            if not isinstance(self._toc, dict):
                raise ValueError('Cannot assign a name when combining in list mode.')
            if name in self._toc:
                raise ValueError(f'File {name} already exists.')

        start: int = self._buffer.tell() - self._file_start
        for chunk in obj:
            self._buffer.write(chunk)

        if name is None:
            cast(list, self._toc).append(start)
        else:
            cast(dict, self._toc)[name] = start
