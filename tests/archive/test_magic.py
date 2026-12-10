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

"""Archives with the new magic (`ARCHIVE_MAGIC`) and the msglc magic side by side."""

from io import BytesIO
from pathlib import Path

import pytest

from nomad_ext.archive import (
    ARCHIVE_MAGIC,
    LEGACY_ARCHIVE_MAGIC,
    FileInfo,
    LazyReader,
    LazyWriter,
    append,
    combine,
    dump,
    is_archive_magic,
)
from nomad_ext.archive.config import config, configure

DATA = {'run': [{'program': {'name': 'VASP'}, 'energies': list(range(100))}]}


def _dump(path: Path, magic: bytes, data: object = DATA) -> Path:
    LazyWriter.set_magic(magic)
    try:
        dump(str(path), data, backend='rust')
    finally:
        LazyWriter.set_magic(ARCHIVE_MAGIC)
    return path


def test_is_archive_magic():
    assert is_archive_magic(ARCHIVE_MAGIC)
    assert is_archive_magic(LEGACY_ARCHIVE_MAGIC)
    assert not is_archive_magic(b'msglc-2024')  # unpadded
    assert not is_archive_magic(ARCHIVE_MAGIC + b'\0')
    assert not is_archive_magic(b'nomad-archive-v2023'.rjust(30, b'\0'))
    assert not is_archive_magic(b'\0' * 30)


@pytest.mark.parametrize('magic', [ARCHIVE_MAGIC, LEGACY_ARCHIVE_MAGIC])
@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_write_and_read_with_either_magic(tmp_path, magic, backend):
    target = tmp_path / 'archive.msg'
    configure(magic=magic)
    dump(str(target), DATA, backend=backend)
    assert target.read_bytes().startswith(magic)

    # Reading does not depend on the magic configured for writing.
    LazyWriter.set_magic(
        ARCHIVE_MAGIC if magic == LEGACY_ARCHIVE_MAGIC else LEGACY_ARCHIVE_MAGIC
    )
    with LazyReader(str(target)) as reader:
        assert reader.read('run/0/program/name') == 'VASP'
        assert reader.to_obj() == DATA
    FileInfo(str(target)).validate()


def test_combine_children_with_mixed_magics(tmp_path):
    legacy = _dump(tmp_path / 'legacy.msg', LEGACY_ARCHIVE_MAGIC)
    new = _dump(tmp_path / 'new.msg', ARCHIVE_MAGIC, {'other': [1, 2, 3]})

    target = tmp_path / 'combined.msg'
    combine(str(target), [FileInfo(str(legacy), 'legacy'), FileInfo(str(new), 'new')])
    assert target.read_bytes().startswith(ARCHIVE_MAGIC)

    with LazyReader(str(target)) as reader:
        assert reader.read('legacy/run/0/program/name') == 'VASP'
        assert reader.read('new/other/1') == 2
        assert b''.join(reader.visit('legacy').raw_data()) == legacy.read_bytes()
        assert b''.join(reader.visit('new').raw_data()) == new.read_bytes()


def test_append_keeps_the_magic_of_the_existing_archive(tmp_path):
    first = _dump(tmp_path / 'first.msg', ARCHIVE_MAGIC)
    second = _dump(tmp_path / 'second.msg', ARCHIVE_MAGIC, {'other': [1, 2, 3]})

    target = tmp_path / 'combined.msg'
    configure(magic=LEGACY_ARCHIVE_MAGIC)
    combine(str(target), [FileInfo(str(first), 'first')])
    assert target.read_bytes().startswith(LEGACY_ARCHIVE_MAGIC)

    configure(magic=ARCHIVE_MAGIC)
    append(str(target), [FileInfo(str(second), 'second')])
    assert target.read_bytes().startswith(LEGACY_ARCHIVE_MAGIC)

    with LazyReader(str(target)) as reader:
        assert reader.read('first/run/0/program/name') == 'VASP'
        assert reader.read('second/other/2') == 3


@pytest.mark.parametrize(
    'magic',
    [
        b'\0' * 30,
        b'nomad-archive-v4'.rjust(30, b'\0'),
        b'msglc-2025'.rjust(30, b'\0'),
    ],
)
def test_unknown_magic_is_rejected(tmp_path, magic):
    content = _dump(tmp_path / 'archive.msg', ARCHIVE_MAGIC).read_bytes()
    target = tmp_path / 'unknown.msg'
    target.write_bytes(magic + content[len(ARCHIVE_MAGIC) :])

    with pytest.raises(ValueError, match='Invalid file format'):
        LazyReader(str(target))
    with pytest.raises(ValueError, match='Invalid file format'):
        FileInfo(str(target)).validate()
    with pytest.raises(ValueError, match='Invalid file format'):
        append(str(target), [FileInfo(None, 'x', obj={'a': 1})])
    with pytest.raises(ValueError, match='Invalid file format'):
        LazyReader(BytesIO(target.read_bytes()))


def test_custom_magic_and_compatibility_check(tmp_path):
    target = tmp_path / 'custom.msg'
    configure(magic=b'custom-format')
    dump(str(target), DATA)
    with LazyReader(str(target)) as reader:
        assert reader.to_obj() == DATA
    # the supported magics stay readable next to a custom one
    assert config.check_compatibility(ARCHIVE_MAGIC)
    assert config.check_compatibility(LEGACY_ARCHIVE_MAGIC)

    # an explicit compatibility check replaces the default one
    configure(compatibility_check=lambda magic: False)
    assert not config.check_compatibility(ARCHIVE_MAGIC)
    with pytest.raises(ValueError, match='Invalid file format'):
        LazyReader(str(target))
