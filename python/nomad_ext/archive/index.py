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

from functools import lru_cache


@lru_cache(maxsize=2**14)
def _is_index(key: str) -> int | None:
    try:
        return int(key)
    except ValueError:
        return None


@lru_cache(maxsize=2**14)
def normalise_index(index: int, total_size: int) -> int:
    return 0 if total_size <= 0 else index % total_size


@lru_cache(maxsize=2**14)
def _normalise_bound(index: int, total_size: int) -> int:
    if total_size <= 0:
        return 0

    remainder = index % total_size
    if index > 0 and remainder == 0:
        return total_size
    return remainder


@lru_cache(maxsize=2**14)
def _is_slice(key: str, total_size: int) -> tuple | None:
    if ':' not in key:
        return None

    parts: list = list(key.split(':'))

    if len(parts) == 2:
        start = 0 if parts[0] == '' else _is_index(parts[0])
        stop = total_size if parts[1] == '' else _is_index(parts[1])

        if start is not None and stop is not None:
            start = normalise_index(start, total_size)
            stop = _normalise_bound(stop, total_size)
            return start, stop, 1

        return None

    if len(parts) == 3:
        start = 0 if parts[0] == '' else _is_index(parts[0])
        step = 1 if parts[1] == '' else _is_index(parts[1])
        stop = total_size if parts[2] == '' else _is_index(parts[2])

        if start is not None and step is not None and stop is not None:
            start = normalise_index(start, total_size)
            stop = _normalise_bound(stop, total_size)
            return start, stop, step

        return None

    return None


@lru_cache(maxsize=2**14)
def to_index(key: str, total_size: int):
    if (int_key := _is_index(key)) is not None:
        return int_key

    if slicing := _is_slice(key, total_size):
        return slice(*slicing)

    return key
