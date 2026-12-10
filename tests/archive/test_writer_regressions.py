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

from contextlib import closing
from io import BytesIO
from tempfile import NamedTemporaryFile, TemporaryFile

import pytest

from nomad_ext.archive import FileInfo, combine, dump
from nomad_ext.archive.reader import LazyReader
from nomad_ext.archive.writer import LazyCombiner, LazyWriter

BUFFER_FACTORIES = [
    pytest.param(
        lambda tmp_path: open(tmp_path / 'buffered-random.msg', 'w+b'),  # noqa: SIM115
        id='buffered-random',
    ),
    pytest.param(lambda tmp_path: TemporaryFile(), id='temporary-file'),  # noqa: SIM115
    # `NamedTemporaryFile` returns a wrapper that is not an `IOBase` on every
    # platform; `TemporaryFile` does the same on Windows.
    pytest.param(
        lambda tmp_path: NamedTemporaryFile(dir=tmp_path),  # noqa: SIM115
        id='named-temporary-file',
    ),
    pytest.param(lambda tmp_path: BytesIO(), id='bytes-io'),
]


@pytest.mark.parametrize('make_buffer', BUFFER_FACTORIES)
def test_lazy_writer_accepts_generic_iobase(tmp_path, make_buffer):
    """Any seekable ``IOBase`` should be usable as a writer target."""
    data = {'numbers': list(range(100)), 'nested': {'value': b'payload'}}

    with closing(make_buffer(tmp_path)) as buffer:
        with LazyWriter(buffer) as writer:
            writer.write(data)

        buffer.flush()
        buffer.seek(0)

        with LazyReader(buffer) as reader:
            assert reader.to_obj() == data


@pytest.mark.parametrize('make_buffer', BUFFER_FACTORIES)
def test_dump_accepts_generic_iobase(tmp_path, make_buffer):
    data = [{'index': index, 'value': index * 2} for index in range(50)]

    with closing(make_buffer(tmp_path)) as buffer:
        dump(buffer, data)

        buffer.flush()
        buffer.seek(0)

        with LazyReader(buffer) as reader:
            assert reader.to_obj() == data


@pytest.mark.parametrize('make_buffer', BUFFER_FACTORIES)
def test_lazy_combiner_accepts_generic_iobase(tmp_path, make_buffer):
    first = tmp_path / 'first.msg'
    second = tmp_path / 'second.msg'
    first_data = list(range(100))
    second_data = {'key': 'value'}
    dump(str(first), first_data)
    dump(str(second), second_data)

    files = [FileInfo(str(first)), FileInfo(str(second))]

    with closing(make_buffer(tmp_path)) as buffer:
        with LazyCombiner(buffer) as combiner:
            for file in files:
                combiner.write(file.chunking('python', None), file.name)

        buffer.flush()
        buffer.seek(0)

        with LazyReader(buffer) as reader:
            assert reader[0].to_obj() == first_data
            assert reader[1].to_obj() == second_data


@pytest.mark.parametrize('make_buffer', BUFFER_FACTORIES)
def test_combine_and_append_with_generic_iobase(tmp_path, make_buffer):
    first = tmp_path / 'first.msg'
    second = tmp_path / 'second.msg'
    first_data = list(range(100))
    second_data = {'key': 'value'}
    dump(str(first), first_data)
    dump(str(second), second_data)

    with closing(make_buffer(tmp_path)) as buffer:
        combine(buffer, FileInfo(str(first)))
        buffer.flush()
        combine(buffer, FileInfo(str(second)), mode='a')
        buffer.flush()
        buffer.seek(0)

        with LazyReader(buffer) as reader:
            assert reader[0].to_obj() == first_data
            assert reader[1].to_obj() == second_data
