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
"""
Compatibility with archives written by the original msglc library.

The fixtures in `data/` were produced by msglc 261027 (see `data/generate_fixtures.py`).
Existing NOMAD deployments store archives in exactly this format, so nomad_ext must
read them and, when configured with `LEGACY_ARCHIVE_MAGIC`, write byte-identical files.
New archives differ from msglc's only in their magic bytes (`ARCHIVE_MAGIC`).
"""

import json
from dataclasses import fields
from pathlib import Path

import pytest

from nomad_ext.archive import FileInfo, combine, dump
from nomad_ext.archive.codec import CBORCodec
from nomad_ext.archive.config import config, configure
from nomad_ext.archive.reader import LazyDict, LazyReader
from nomad_ext.archive.writer import (
    ARCHIVE_MAGIC,
    LEGACY_ARCHIVE_MAGIC,
    SUPPORTED_MAGICS,
    LazyWriter,
)
from tests.archive.data.generate_fixtures import (
    COMMON_SETTINGS,
    ENTRY_IDS,
    THRESHOLDS,
)

DATA_DIR = Path(__file__).parent / 'data'


@pytest.fixture(scope='module')
def input_data() -> dict:
    return json.loads((DATA_DIR / 'input.json').read_text())


@pytest.fixture
def fixture_settings(request):
    """Apply the settings the fixtures were generated with and restore afterwards."""
    saved = {f.name: getattr(config, f.name) for f in fields(config)}
    configure(
        small_obj_optimization_threshold=request.param,
        magic=LEGACY_ARCHIVE_MAGIC,
        **COMMON_SETTINGS,
    )
    yield request.param
    for name, value in saved.items():
        setattr(config, name, value)


def test_magic_bytes_are_frozen():
    assert LEGACY_ARCHIVE_MAGIC == b'\0' * 20 + b'msglc-2024'
    assert ARCHIVE_MAGIC == b'\0' * 14 + b'nomad-archive-v3'
    assert set(SUPPORTED_MAGICS) == {ARCHIVE_MAGIC, LEGACY_ARCHIVE_MAGIC}
    for path in DATA_DIR.glob('*.msg'):
        assert path.read_bytes().startswith(LEGACY_ARCHIVE_MAGIC)


def test_new_archives_use_the_new_magic():
    assert LazyWriter.magic == ARCHIVE_MAGIC


@pytest.mark.parametrize('kind', ['python', 'rust', 'cbor', 'combined'])
@pytest.mark.parametrize('threshold', THRESHOLDS)
def test_read_msglc_archives(input_data, kind, threshold):
    with LazyReader(str(DATA_DIR / f'{kind}_{threshold}.msg')) as reader:
        assert sorted(reader.keys()) == sorted(ENTRY_IDS)
        for entry_id in ENTRY_IDS:
            entry = reader[entry_id]
            assert entry == input_data[entry_id]
            # partial access of a nested value
            assert entry['data'] == input_data[entry_id]['data']
        assert reader.to_obj() == input_data


def test_fixtures_exercise_lazy_structure():
    """The small threshold fixtures must contain nested lazy containers."""
    with LazyReader(str(DATA_DIR / 'python_256.msg')) as reader:
        assert isinstance(reader.unwrap(), LazyDict)
        assert isinstance(reader[ENTRY_IDS[0]], LazyDict)


@pytest.mark.parametrize('fixture_settings', THRESHOLDS, indirect=True)
@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_write_identical_to_msglc(tmp_path, input_data, fixture_settings, backend):
    threshold = fixture_settings

    target = tmp_path / 'archive.msg'
    dump(str(target), input_data, backend=backend)
    assert target.read_bytes() == (DATA_DIR / f'{backend}_{threshold}.msg').read_bytes()

    target = tmp_path / 'cbor.msg'
    dump(str(target), input_data, backend=backend, packer=CBORCodec)
    assert target.read_bytes() == (DATA_DIR / f'cbor_{threshold}.msg').read_bytes()

    target = tmp_path / 'combined.msg'
    combine(
        str(target),
        [FileInfo(None, entry_id, obj=input_data[entry_id]) for entry_id in ENTRY_IDS],
        backend=backend,
    )
    assert target.read_bytes() == (DATA_DIR / f'combined_{threshold}.msg').read_bytes()


@pytest.mark.parametrize('fixture_settings', THRESHOLDS, indirect=True)
def test_rewrite_from_lazy_reader_is_identical(tmp_path, fixture_settings):
    """Re-serialising a lazily read msglc archive reproduces it exactly."""
    threshold = fixture_settings
    source = DATA_DIR / f'python_{threshold}.msg'
    target = tmp_path / 'copy.msg'
    with LazyReader(str(source)) as reader:
        dump(str(target), reader, backend='rust')
    assert target.read_bytes() == source.read_bytes()


@pytest.mark.parametrize('fixture_settings', THRESHOLDS, indirect=True)
@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_new_magic_is_the_only_difference(
    tmp_path, input_data, fixture_settings, backend
):
    """With the default magic, the output differs from msglc only in the magic bytes."""
    threshold = fixture_settings
    LazyWriter.set_magic(ARCHIVE_MAGIC)

    def expected(name: str, magic_count: int) -> bytes:
        legacy = (DATA_DIR / name).read_bytes()
        # combined archives also contain the magic of each child archive
        assert legacy.count(LEGACY_ARCHIVE_MAGIC) == magic_count
        return legacy.replace(LEGACY_ARCHIVE_MAGIC, ARCHIVE_MAGIC)

    target = tmp_path / 'archive.msg'
    dump(str(target), input_data, backend=backend)
    assert target.read_bytes() == expected(f'{backend}_{threshold}.msg', 1)

    target = tmp_path / 'cbor.msg'
    dump(str(target), input_data, backend=backend, packer=CBORCodec)
    assert target.read_bytes() == expected(f'cbor_{threshold}.msg', 1)

    target = tmp_path / 'combined.msg'
    combine(
        str(target),
        [FileInfo(None, entry_id, obj=input_data[entry_id]) for entry_id in ENTRY_IDS],
        backend=backend,
    )
    combined = expected(f'combined_{threshold}.msg', 1 + len(ENTRY_IDS))
    assert target.read_bytes() == combined
