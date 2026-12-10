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

from collections import deque
from collections.abc import Mapping
from typing import TYPE_CHECKING, cast

from .config import config

if TYPE_CHECKING:
    from collections.abc import Callable

    from .codec import LazyCodec
    from .config import BufferWriter


def _group_into_batches(
    starts: list[int], ends: list[int], threshold: int
) -> list[tuple[int, int, int]]:
    groups: list[tuple[int, int, int]] = []

    group_size: int = 0
    group_start: int = starts[0]
    group_end: int = ends[0]

    for i in range(len(starts)):
        group_size += 1
        group_end = ends[i]
        if group_end >= group_start + threshold:
            groups.append((group_size, group_start, group_end))
            group_start = group_end
            group_size = 0

    if group_size:
        groups.append((group_size, group_start, group_end))

    return groups


def _flexible_yield(obj):
    if isinstance(obj, deque):
        while obj:
            yield obj.popleft()
    else:
        yield from obj


class TOC:
    # noinspection PyTypeChecker
    def __init__(
        self,
        *,
        packer: LazyCodec,
        buffer: BufferWriter,
        transform: Callable | None = None,
    ):
        self._buffer: BufferWriter = buffer
        self._packer: LazyCodec = packer
        self._initial_pos = self._buffer.tell()
        self._pos: int = 0

        def plain_forward(obj):
            return obj

        self._transform: Callable = transform or plain_forward

    # noinspection SpellCheckingInspection
    def _writeb(self, data: bytes):
        self._buffer.write(data)
        self._pos += len(data)

    def _pack(self, obj) -> tuple:
        def _generate(_start: int) -> tuple:
            return None, [_start, self._pos], self._pos <= _start + config.trivial_size

        from .reader import LazyDict, LazyList, LazyReader

        if isinstance(obj, LazyReader):
            obj = obj.unwrap()

        if not isinstance(obj, (LazyDict, LazyList, Mapping, list, set, tuple)):
            start_pos = self._pos
            self._writeb(self._packer.encode(obj))
            return _generate(start_pos)

        if isinstance(obj, tuple):
            obj = list(obj)
        elif isinstance(obj, set):
            obj = sorted(obj)

        start_pos = self._pos

        obj_len: int
        obj_toc: dict | list
        all_small_obj: bool
        if isinstance(obj, (LazyDict, Mapping)):
            if type(obj) in (LazyDict, dict):
                obj_len = len(obj)
                gen_obj = _flexible_yield(self._transform(obj.items()))
            else:
                obj_len = len(deque_obj := deque(self._transform(obj.items())))
                gen_obj = _flexible_yield(deque_obj)

            self._writeb(self._packer.write_map_header(obj_len))
            obj_toc = {}
            for k, v in gen_obj:
                self._writeb(self._packer.encode(k))
                obj_toc[k] = self._pack(v)
            all_small_obj = all(v[2] for v in cast(dict, obj_toc).values())
        elif isinstance(obj, (LazyList, list)):
            if type(obj) not in (LazyList, list):
                obj = deque(obj)

            obj_len = len(obj)
            self._writeb(self._packer.write_array_header(obj_len))

            obj_toc = [self._pack(v) for v in _flexible_yield(self._transform(obj))]
            all_small_obj = all(v[2] for v in obj_toc)
        else:
            # noinspection PyStringConversionWithoutDunderMethod
            raise ValueError(f'Expecting dict or list, got {obj.__class__}.')

        if self._pos < start_pos + config.small_obj_optimization_threshold:
            return _generate(start_pos)

        if not all_small_obj:
            return (obj_toc, [start_pos, self._pos], False)

        if isinstance(obj, Mapping) or obj_len == 0:
            # we do not consider further optimization for dicts with all trivial children
            # since storing the structure is more expensive than storing the data
            # and since the TOC is read once, there is no motivation to chunk the actual data
            # we thus treat it as a leaf node
            return _generate(start_pos)

        groups = _group_into_batches(
            [v[1][0] for v in obj_toc],
            [v[1][1] for v in obj_toc],
            config.small_obj_optimization_threshold,
        )

        return (None, groups, False) if len(groups) > 1 else _generate(start_pos)

    def pack(self, obj) -> dict:
        def _serialize(tree):
            t, p, _ = tree
            result = {'p': p}
            if isinstance(t, list):
                result['t'] = [_serialize(v) for v in t]
            elif isinstance(t, dict):
                result['t'] = {k: _serialize(v) for k, v in t.items()}
            return result

        return _serialize(self._pack(obj))
