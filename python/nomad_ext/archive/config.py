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

import gc
import os
from dataclasses import dataclass
from io import IOBase
from tempfile import _TemporaryFileWrapper
from threading import Lock
from typing import TYPE_CHECKING, BinaryIO

from nomad_ext.archive.utility import MockIO

# `tempfile.NamedTemporaryFile`, which is also what `TemporaryFile` is on
# Windows, returns a `_TemporaryFileWrapper`. It delegates to a file object but
# is not an `IOBase` subclass.
BufferWriterType = (BinaryIO, IOBase, _TemporaryFileWrapper)
BufferReaderType = BufferWriterType + (MockIO,)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import TypeAlias

    from fsspec import AbstractFileSystem as FileSystem

    # `IOBase` covers file objects such as fsspec's, which subclass it directly.
    # typeshed declares `IOBase.read()` without a size argument for Python 3.11,
    # so `buffer.read(size)` calls carry `ty: ignore[too-many-positional-arguments]`.
    # `_TemporaryFileWrapper[bytes]` is a binary `NamedTemporaryFile` (see
    # `BufferWriterType`), which is neither a `BinaryIO` nor an `IOBase` to type
    # checkers.
    BufferWriter: TypeAlias = BinaryIO | IOBase | _TemporaryFileWrapper[bytes]
    BufferReader: TypeAlias = BufferWriter | MockIO


@dataclass
class Config:
    small_obj_optimization_threshold: int = 2**13  # 8KB
    write_buffer_size: int = 2**23  # 8MB
    read_buffer_size: int = 2**16  # 64KB
    fast_loading: bool = True
    fast_loading_threshold: float = 0.3
    trivial_size: int = 20
    disable_gc: bool = False
    simple_repr: bool = True
    copy_chunk_size: int = 2**24  # 16MB
    enable_custom_container: bool = True
    has_set: bool = True
    has_tuple: bool = True
    fs: FileSystem | None = None
    compatibility_check: Callable[[bytes], bool] | None = None
    tmp_dir: str | None = None

    def check_compatibility(self, magic: bytes) -> bool:
        """
        Return whether the given magic bytes identify a supported archive.

        Uses `compatibility_check` if configured. Otherwise accepts the magic that
        `LazyWriter` currently writes (see `configure(magic=...)`) and every magic in
        `SUPPORTED_MAGICS`, so archives written by msglc remain readable.
        """
        if self.compatibility_check is not None:
            return self.compatibility_check(magic)

        from .writer import LazyWriter, is_archive_magic

        return magic == LazyWriter.magic or is_archive_magic(magic)


config = Config()

max_magic_len: int = 30


def configure(
    *,
    small_obj_optimization_threshold: int | None = None,
    write_buffer_size: int | None = None,
    read_buffer_size: int | None = None,
    fast_loading: bool | None = None,
    fast_loading_threshold: int | float | None = None,
    trivial_size: int | None = None,
    disable_gc: bool | None = None,
    simple_repr: bool | None = None,
    copy_chunk_size: int | None = None,
    enable_custom_container: bool | None = None,
    has_set: bool | None = None,
    has_tuple: bool | None = None,
    magic: bytes | None = None,
    fs: FileSystem | None = None,
    compatibility_check: Callable[[bytes], bool] | None = None,
    tmp_dir: str | None = None,
):
    """
    This function is used to configure the settings. It accepts any number of keyword arguments.
    The function updates the values of the configuration parameters if they are provided in the arguments.

    :param small_obj_optimization_threshold:
            The threshold (in bytes) for small object optimization.
            Objects smaller than this threshold are not indexed.
    :param write_buffer_size:
            The size (in bytes) for the write buffer.
    :param read_buffer_size:
            The size (in bytes) for the read buffer.
    :param fast_loading:
            Flag to enable or disable fast loading.
            If enabled, the container will be read in one go, instead of reading each child separately.
    :param fast_loading_threshold:
            The threshold (0 to 1) for fast loading.
            With the fast loading flag turned on, fast loading will be performed if the number of
            already read children over the total number of children is smaller than this threshold.
    :param trivial_size:
            The size (in bytes) considered trivial, around a dozen bytes.
            Objects smaller than this size are considered trivial.
            For a list of trivial objects, the container will be indexed in a blocked fashion.
    :param disable_gc:
            Flag to enable or disable garbage collection.
    :param simple_repr:
            Flag to enable or disable simple representation used in the __repr__ method.
            If turned on, __repr__ will not incur any disk I/O.
    :param copy_chunk_size:
            The size (in bytes) for the copy chunk.
    :param enable_custom_container:
            If enabled, the packer checks custom containers derived from standard `list` and `dict`.
            This allows for example streaming data generation but the trade-off is performance.
    :param has_set:
            If enabled, the packer checks `set` instances and sorts and packs as `list`.
    :param has_tuple:
            If enabled, the packer checks `tuple` instances and packs as `list`.
    :param magic:
            Magic bytes (max length: 30) written at the start of new archives, used to identify
            the file format version. Defaults to `ARCHIVE_MAGIC`. Pass `LEGACY_ARCHIVE_MAGIC`
            to write archives that msglc-based readers can still open.
    :param fs:
            The global `FileSystem` object that will be used by default so that there is no need to provide this for every function call.
            It is used to 1) read data by readers, 2) write output by writers/combiners.
            To specify where combiners read input files **from**, assign a specific `FileSystem` object to each `FileInfo`.
    :param compatibility_check:
            A function that returns a boolean based on the input magic bytes.
    :param tmp_dir:
            Directory for temporary files and directories created while writing or combining archives.
            If not given, the system default temporary directory is used.
    """
    if (
        isinstance(small_obj_optimization_threshold, int)
        and small_obj_optimization_threshold > 0
    ):
        config.small_obj_optimization_threshold = small_obj_optimization_threshold
        if config.trivial_size > config.small_obj_optimization_threshold:
            config.trivial_size = config.small_obj_optimization_threshold

    if isinstance(write_buffer_size, int) and write_buffer_size > 0:
        config.write_buffer_size = write_buffer_size

    if isinstance(read_buffer_size, int) and read_buffer_size > 0:
        config.read_buffer_size = read_buffer_size

    if isinstance(fast_loading, bool):
        config.fast_loading = fast_loading

    if (
        isinstance(fast_loading_threshold, (int, float))
        and 0 <= fast_loading_threshold <= 1
    ):
        config.fast_loading_threshold = fast_loading_threshold

    if isinstance(trivial_size, int) and trivial_size > 0:
        config.trivial_size = trivial_size
        if config.trivial_size > config.small_obj_optimization_threshold:
            config.small_obj_optimization_threshold = config.trivial_size

    if isinstance(disable_gc, bool):
        config.disable_gc = disable_gc

    if isinstance(simple_repr, bool):
        config.simple_repr = simple_repr

    if isinstance(copy_chunk_size, int) and copy_chunk_size > 0:
        config.copy_chunk_size = copy_chunk_size

    if isinstance(enable_custom_container, bool):
        config.enable_custom_container = enable_custom_container

    if isinstance(has_set, bool):
        config.has_set = has_set
    if isinstance(has_tuple, bool):
        config.has_tuple = has_tuple

    config.fs = fs

    config.compatibility_check = compatibility_check

    if isinstance(tmp_dir, str) and tmp_dir:
        config.tmp_dir = tmp_dir

    if isinstance(magic, bytes) and 0 < len(magic) <= max_magic_len:
        from nomad_ext.archive import LazyWriter

        LazyWriter.set_magic(magic)


def get_tmp_dir() -> str | None:
    """
    Return the directory to use for temporary files, creating it if necessary.

    Returns `None` if no `tmp_dir` is configured, in which case `tempfile` falls back
    to the system default temporary directory.
    """
    if config.tmp_dir:
        os.makedirs(config.tmp_dir, exist_ok=True)
    return config.tmp_dir


_gc_counter: int = 0
_gc_lock = Lock()


def increment_gc_counter():
    global _gc_counter

    if config.disable_gc:
        with _gc_lock:
            if _gc_counter == 0:
                gc.disable()
            _gc_counter += 1

    return _gc_counter


def decrement_gc_counter():
    global _gc_counter

    if config.disable_gc:
        with _gc_lock:
            _gc_counter -= 1
            if _gc_counter < 0:
                raise RuntimeError(
                    'GC counter underflow, check the call to increment_gc_counter() and decrement_gc_counter().'
                )
            if _gc_counter == 0:
                gc.enable()
                _ = gc.collect()  # force collection

    return _gc_counter
