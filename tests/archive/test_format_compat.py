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

The fixtures in `data/` were produced by msglc 261027 (see `data/generate_fixtures.py`):
binary archives for small inputs and, in `golden_digests.json`, sha256 digests for
larger inputs written with NOMAD's settings.
Existing NOMAD deployments store archives in exactly this format, so nomad_ext must
read them and, when configured with `LEGACY_ARCHIVE_MAGIC`, write byte-identical files.
New archives differ from msglc's only in their magic bytes (`ARCHIVE_MAGIC`).
"""

import hashlib
import json
import tempfile
from dataclasses import fields
from functools import cache
from pathlib import Path

import msgspec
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
    DIGEST_CASES,
    DIGEST_KINDS,
    ENTRY_IDS,
    THRESHOLDS,
    input_digest,
    write_kind,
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


GOLDEN_DIGESTS: dict[str, str] = json.loads(
    (DATA_DIR / 'golden_digests.json').read_text()
)
NX_API = {
    'dump': dump,
    'combine': combine,
    'FileInfo': FileInfo,
    'CBORCodec': CBORCodec,
}


@cache
def _case_data(case: str) -> dict:
    return DIGEST_CASES[case][1]()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_golden_digests_cover_all_cases():
    assert set(GOLDEN_DIGESTS) == {
        f'{case}/{kind}' for case in DIGEST_CASES for kind in ('input', *DIGEST_KINDS)
    }


@pytest.mark.parametrize('case', list(DIGEST_CASES))
def test_digest_inputs_are_platform_independent(case):
    """
    The generated inputs equal the ones the digests were made from.

    If this fails, the digest failures of the same case come from the input, not from
    the writer: the generator uses something whose result depends on the platform.
    """
    assert input_digest(_case_data(case)) == GOLDEN_DIGESTS[f'{case}/input'], (
        f'the input of {case!r} differs on this platform; see `nomad_entry`'
    )


@pytest.mark.parametrize('kind', DIGEST_KINDS)
@pytest.mark.parametrize('case', list(DIGEST_CASES))
def test_write_matches_msglc_digests(tmp_path, case, kind):
    """With NOMAD's settings and the legacy magic, the bytes equal msglc's."""
    settings, _ = DIGEST_CASES[case]
    configure(**settings, magic=LEGACY_ARCHIVE_MAGIC)
    output = write_kind(NX_API, kind, _case_data(case), tmp_path / 'archive.msg')
    assert _sha256(output) == GOLDEN_DIGESTS[f'{case}/{kind}']


@pytest.mark.parametrize('case', list(DIGEST_CASES))
def test_new_magic_matches_msglc_digests(tmp_path, case):
    """With the new magic, the output differs from msglc's only in the magic bytes."""
    settings, _ = DIGEST_CASES[case]
    configure(**settings, magic=ARCHIVE_MAGIC)
    output = write_kind(NX_API, 'combined', _case_data(case), tmp_path / 'archive.msg')
    legacy = output.replace(ARCHIVE_MAGIC, LEGACY_ARCHIVE_MAGIC)
    assert _sha256(legacy) == GOLDEN_DIGESTS[f'{case}/combined']


@pytest.mark.parametrize('case', list(DIGEST_CASES))
def test_golden_cases_round_trip(tmp_path, case):
    """The golden archives decode to their input, NaN and bytes included."""
    settings, _ = DIGEST_CASES[case]
    configure(**settings, magic=LEGACY_ARCHIVE_MAGIC)
    data = _case_data(case)
    target = tmp_path / 'archive.msg'
    write_kind(NX_API, 'rust', data, target)
    with LazyReader(str(target)) as reader:
        assert msgspec.msgpack.encode(reader.to_obj()) == msgspec.msgpack.encode(data)


def test_nomad_large_uses_blocked_lists(tmp_path):
    """`nomad_large` must exercise the blocked list layout under the 4 MiB threshold."""
    settings, _ = DIGEST_CASES['nomad_large']
    configure(**settings, magic=LEGACY_ARCHIVE_MAGIC)
    target = tmp_path / 'archive.msg'
    write_kind(NX_API, 'rust', _case_data('nomad_large'), target)
    with LazyReader(str(target)) as reader:
        energies = reader.read(
            'entry_id/results/properties/electronic/dos_electronic/0/energies'
        )
        assert energies._toc is None  # blocks of small items, no per-item TOC
        assert len(energies._pos) > 1


def test_named_temporary_file_target(tmp_path):
    """A `NamedTemporaryFile` target (as in NOMAD's bundles) gives the same bytes."""
    settings, _ = DIGEST_CASES['edge_nomad']
    configure(**settings, magic=LEGACY_ARCHIVE_MAGIC)
    with tempfile.NamedTemporaryFile(dir=tmp_path) as target:
        dump(target, _case_data('edge_nomad'))
        # read through the same handle: Windows refuses to open the file a second
        # time by name while it is open with delete=True
        target.seek(0)
        output = target.read()
    assert _sha256(output) == GOLDEN_DIGESTS['edge_nomad/python']
