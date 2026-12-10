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

from time import sleep
from typing import TYPE_CHECKING

from upath import UPath

if TYPE_CHECKING:
    from io import BytesIO


class MockIO:
    """
    File-like wrapper that simulates slow storage by delaying seeks and reads.

    Intended for tests and benchmarks of the lazy reader.
    """

    def __init__(
        self,
        path: str | UPath | BytesIO,
        mode: str,
        seek_delay: float = 0,
        read_speed: int | list = 1 * 2**20,
        fs=None,
    ):
        self._path = path if isinstance(path, (str, UPath)) else None
        if isinstance(path, str):
            if fs:
                self._io = fs.open(path, mode)
            else:
                self._io = open(path, mode)  # noqa: SIM115
        elif isinstance(path, UPath):
            self._io = path.open(mode)
        else:
            self._io = path
        self._seek_delay: float = seek_delay
        self._read_speed: int | list = read_speed

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def _actual_speed(self, size):
        if isinstance(self._read_speed, int):
            return self._read_speed

        for min_size, speed in self._read_speed:
            if size < min_size:
                return speed

        return self._read_speed[-1][1]

    def tell(self):
        return self._io.tell()

    def seek(self, offset: int):
        sleep(self._seek_delay)
        self._io.seek(offset)

    def read(self, size: int):
        sleep(size / self._actual_speed(size))
        return self._io.read(size)

    def close(self):
        if self._path is not None:
            self._io.close()

    @property
    def closed(self):
        return self._io.closed
