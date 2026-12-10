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

import struct
from abc import ABC, abstractmethod
from inspect import isclass
from io import BytesIO

import cbor2
import msgpack
import msgspec


class LazyCodec(ABC):
    protocol = ''

    def __str__(self):
        return self.__class__.__name__

    @abstractmethod
    def encode(self, data):
        raise NotImplementedError

    @abstractmethod
    def decode(self, data):
        raise NotImplementedError

    @abstractmethod
    def stream_decode(self, data):
        raise NotImplementedError

    @abstractmethod
    def write_array_header(self, n):
        raise NotImplementedError

    @abstractmethod
    def write_map_header(self, n):
        raise NotImplementedError


class CBORCodec(LazyCodec):
    protocol = 'cbor'

    def encode(self, data):
        return cbor2.dumps(data)

    def decode(self, data):
        return cbor2.loads(data)

    def stream_decode(self, data):
        decoder = cbor2.CBORDecoder(BytesIO(data))
        while True:
            try:
                yield decoder.decode()
            except cbor2.CBORDecodeEOF:
                break

    def write_array_header(self, n):
        if n <= 23:
            return struct.pack('B', 0x80 | n)
        elif n <= 0xFF:
            return struct.pack('>BB', 0x98, n)
        elif n <= 0xFFFF:
            return struct.pack('>BH', 0x99, n)
        elif n <= 0xFFFFFFFF:
            return struct.pack('>BI', 0x9A, n)
        elif n <= 0xFFFFFFFFFFFFFFFF:
            return struct.pack('>BQ', 0x9B, n)
        else:
            raise ValueError('Array is too large')

    def write_map_header(self, n):
        if n <= 23:
            return struct.pack('B', 0xA0 | n)
        elif n <= 0xFF:
            return struct.pack('>BB', 0xB8, n)
        elif n <= 0xFFFF:
            return struct.pack('>BH', 0xB9, n)
        elif n <= 0xFFFFFFFF:
            return struct.pack('>BI', 0xBA, n)
        elif n <= 0xFFFFFFFFFFFFFFFF:
            return struct.pack('>BQ', 0xBB, n)
        else:
            raise ValueError('Dict is too large')


class MsgpackCodecBase(LazyCodec, ABC):
    protocol = 'msgpack'

    def stream_decode(self, data):
        yield from msgpack.Unpacker(BytesIO(data))

    def write_array_header(self, n):
        if n <= 0x0F:
            return struct.pack('B', 0x90 + n)
        elif n <= 0xFFFF:
            return struct.pack('>BH', 0xDC, n)
        elif n <= 0xFFFFFFFF:
            return struct.pack('>BI', 0xDD, n)
        else:
            raise ValueError('Array is too large')

    def write_map_header(self, n):
        if n <= 0x0F:
            return struct.pack('B', 0x80 + n)
        elif n <= 0xFFFF:
            return struct.pack('>BH', 0xDE, n)
        elif n <= 0xFFFFFFFF:
            return struct.pack('>BI', 0xDF, n)
        else:
            raise ValueError('Dict is too large')


class MsgpackCodec(MsgpackCodecBase):
    def __init__(self):
        self._packer = msgpack.Packer()
        self._unpacker = msgpack.Unpacker()

    def encode(self, data):
        return self._packer.pack(data)

    def decode(self, data):
        self._unpacker.feed(data)
        return self._unpacker.unpack()


class MsgspecCodec(MsgpackCodecBase):
    def __init__(self):
        self._packer = msgspec.msgpack.Encoder()
        self._unpacker = msgspec.msgpack.Decoder()

    def encode(self, data):
        return self._packer.encode(data)

    def decode(self, data):
        return self._unpacker.decode(data)


def acquire_codec(codec: type[LazyCodec] | LazyCodec | None) -> LazyCodec:
    if isinstance(codec, LazyCodec):
        return codec

    if isclass(codec) and issubclass(codec, LazyCodec):
        return codec()

    if codec is None:
        return MsgspecCodec()

    raise TypeError('Need a valid codec.')
