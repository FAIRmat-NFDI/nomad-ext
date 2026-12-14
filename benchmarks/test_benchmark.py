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
Archive benchmarks, ported from msglc's `tests/test_benchmark.py`.

Each benchmark runs for every implementation (`impl`, see `conftest.py`) and is grouped
by its other parameters, so `nomad_ext` and `msglc` appear next to each other. The
numpy, ormsgpack and native CBOR writer benchmarks of msglc are not ported: nomad_ext
does not have these features. The `test_nomad_*` benchmarks use NOMAD's settings.
"""

from __future__ import annotations

import io
import random
from functools import cache
from pathlib import Path

import cbor2
import msgpack
import pytest
from fsspec.implementations.local import LocalFileSystem

from benchmarks.conftest import Impl
from tests.archive.data.generate_fixtures import NOMAD_SETTINGS, nomad_entry
from tests.archive.generate import generate_random_json


def find_all_paths(obj, path=None, path_list=None) -> list[list]:
    """Return the paths of all leaves of a plain JSON-like object."""
    if path_list is None:
        path_list = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            find_all_paths(value, [*(path or []), key], path_list)
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            find_all_paths(value, [*(path or []), index], path_list)
    elif path:
        path_list.append(path)
    return path_list


def goto_path(obj, path):
    for key in path:
        obj = obj[key]
    return obj


def _packer(impl: Impl, name: str):
    return impl.codec.MsgspecCodec() if name == 'msgspec' else impl.codec.CBORCodec


# --- ported from msglc --------------------------------------------------------------


@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_random_read(impl, group, tmp_path, random_medium_data, backend):
    """1000 random leaf reads from a medium random archive (`test_random_benchmark`)."""
    impl.configure(small_obj_optimization_threshold=8192)
    target = str(tmp_path / 'archive.msg')
    impl.package.dump(target, random_medium_data, backend=backend)
    paths = find_all_paths(random_medium_data)
    random.Random(0).shuffle(paths)
    paths = paths[:1000]

    def read():
        with impl.reader.LazyReader(target) as reader:
            for p in paths:
                reader.read(p)

    group.pedantic(read, rounds=20, warmup_rounds=2)
    with impl.reader.LazyReader(target) as reader:
        for p in paths[:100]:
            assert impl.reader.to_obj(reader.read(p)) == goto_path(
                random_medium_data, p
            )


def _large_array_archive(array):
    return {
        'run': {
            'program_name': 'VASP',
            'method': {'basis_sets': 'plane waves'},
            'system': [
                {'atom_labels': ['H', 'H']},
                {'atom_labels': ['H', 'H'], 'symmetry': {'space_group': 4}},
            ],
        },
        'repo_entry': {'chemical_formula': 'H2'},
        'large_list': array,
    }


@pytest.mark.parametrize('packer', ['msgspec', 'cbor'])
@pytest.mark.parametrize('backend', ['python', 'rust'])
@pytest.mark.parametrize('num_type', [float, int])
def test_pack_large_array(impl, group, tmp_path, num_type, backend, packer):
    """
    Write a 20000-element numerical list (`test_pack_large_array`).

    With `packer='cbor'` and `backend='rust'`, msglc used its native CBOR writer while
    nomad_ext falls back to the Python writer.
    """
    data = _large_array_archive([num_type(x) for x in range(20000)])
    target = str(tmp_path / 'large_array.msg')
    group(
        impl.package.dump, target, data, backend=backend, packer=_packer(impl, packer)
    )


@pytest.mark.parametrize('packer', ['msgspec', 'cbor'])
@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_random_huge_json(impl, group, tmp_path, random_huge_data, backend, packer):
    """Write a large random archive (`test_random_huge_json`)."""
    impl.configure(enable_custom_container=False, has_set=False, has_tuple=False)
    target = str(tmp_path / 'data.msg')
    group.pedantic(
        impl.package.dump,
        args=(target, random_huge_data),
        kwargs={'backend': backend, 'packer': _packer(impl, packer)},
        rounds=5,
        warmup_rounds=1,
    )


@pytest.mark.parametrize('packer', ['msgpack', 'cbor'])
def test_random_huge_json_reference(benchmark, tmp_path, random_huge_data, packer):
    """Plain (non-lazy) msgpack/cbor2 dump of the same data, as a lower bound."""
    module = msgpack if packer == 'msgpack' else cbor2
    target = tmp_path / 'data.bin'

    def reference_dump():
        with open(target, 'wb') as f:
            module.dump(random_huge_data, f)

    benchmark.group = f'test_random_huge_json[backend=reference,packer={packer}]'
    benchmark.pedantic(reference_dump, rounds=5, warmup_rounds=1)


@cache
def _matrix_data() -> tuple[dict, list[str]]:
    rnd = random.getstate()
    random.seed(20261211)
    archive = {'id': generate_random_json(4, 4)}
    random.setstate(rnd)
    paths = ['/'.join(map(str, p)) for p in find_all_paths(archive)]
    random.Random(1).shuffle(paths)
    return archive, paths


@pytest.mark.parametrize('unpacker', ['vanilla', 'msgspec'])
@pytest.mark.parametrize('total', [2, 4])
@pytest.mark.parametrize('size', [13, 16, 20, 24])
def test_matrix(impl, group, tmp_path, size, total, unpacker):
    """
    `visit()` 10**total random paths in an archive written with threshold 2**size
    (`test_matrix`).
    """
    archive, paths = _matrix_data()
    impl.configure(
        small_obj_optimization_threshold=2**size,
        enable_custom_container=False,
        has_tuple=False,
        has_set=False,
    )
    target = str(tmp_path / f'archive_{size}.msg')
    impl.package.dump(target, archive)
    paths = (paths * (10**total // len(paths) + 1))[: 10**total]
    codec = (
        impl.codec.MsgpackCodec()
        if unpacker == 'vanilla'
        else impl.codec.MsgspecCodec()
    )

    def visit():
        with impl.reader.LazyReader(target, unpacker=codec) as reader:
            for p in paths:
                reader.visit(p)

    group.pedantic(visit, rounds=10, warmup_rounds=1)


@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_serialize_large_json(impl, group, tmp_path, repo_data, backend):
    """Write conda-forge's repodata.json (`test_serialize_large_json`, needs --repodata)."""
    impl.configure(enable_custom_container=False, has_tuple=False, has_set=False)
    target = str(tmp_path / 'repo_data.msg')
    group.pedantic(
        impl.package.dump,
        args=(target, repo_data),
        kwargs={'backend': backend},
        rounds=3,
    )


@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_repack_large_json(impl, tmp_path, repo_data, backend):
    """Re-serialising a lazily read archive reproduces it byte by byte (needs --repodata)."""
    first, second = tmp_path / 'repo_data.msg', tmp_path / 'repo_data_copy.msg'
    impl.package.dump(str(first), repo_data, backend=backend)
    with impl.reader.LazyReader(str(first), cached=False) as reader:
        assert type(reader.unwrap()) in (impl.reader.LazyList, impl.reader.LazyDict)
        impl.package.dump(str(second), reader, backend=backend)
    assert first.read_bytes() == second.read_bytes()


# --- NOMAD's settings and access patterns ---------------------------------------------

SIZES = {
    # name: (calculations, array length); about 10 KB, 7 MB and 110 MB of archive
    'small': (1, 100),
    'medium': (200, 20000),
    'large': (1000, 60000),
}
ROUNDS = {'small': 50, 'medium': 10, 'large': 3}


@cache
def _nomad_entry(size: str) -> dict:
    n_calcs, array_len = SIZES[size]
    return {
        'entry_id': nomad_entry(seed=len(size), n_calcs=n_calcs, array_len=array_len)
    }


def _nomad(impl: Impl):
    impl.configure(**NOMAD_SETTINGS)
    impl.writer.LazyWriter.set_magic(impl.legacy_magic())


def _write_nomad(impl: Impl, path: Path, size: str) -> str:
    target = str(path / f'{size}.msg')
    impl.package.dump(target, _nomad_entry(size), backend='rust')
    return target


@pytest.mark.parametrize('size', list(SIZES))
@pytest.mark.parametrize('target', ['path', 'bytesio'])
def test_nomad_write(impl, group, tmp_path, size, target):
    """
    Write an entry archive like `nomad.archive.utils.write_archive`.

    A path uses the Rust writer; a file object (bundles) uses the Python writer.
    """
    _nomad(impl)
    data = _nomad_entry(size)

    def write():
        if target == 'path':
            impl.package.dump(str(tmp_path / 'entry.msg'), data, backend='rust')
        else:
            impl.package.dump(io.BytesIO(), data, backend='rust')

    group.pedantic(write, rounds=ROUNDS[size], warmup_rounds=1)


@pytest.mark.parametrize('size', list(SIZES))
def test_nomad_read_full(impl, group, tmp_path, size):
    """Open an entry archive and decode it completely (`to_json` in NOMAD)."""
    _nomad(impl)
    target = _write_nomad(impl, tmp_path, size)

    def read():
        with impl.reader.LazyReader(target) as reader:
            return reader.to_obj()

    group.pedantic(read, rounds=ROUNDS[size], warmup_rounds=1)


@pytest.mark.parametrize('size', ['medium', 'large'])
def test_nomad_read_lazy(impl, group, tmp_path, size):
    """1000 random leaf reads in an entry archive, as the required/graph readers do."""
    _nomad(impl)
    target = _write_nomad(impl, tmp_path, size)
    paths = find_all_paths(_nomad_entry(size))
    paths = random.Random(2).sample(paths, 1000)

    def read():
        with impl.reader.LazyReader(target) as reader:
            for p in paths:
                reader.read(p)

    group.pedantic(read, rounds=ROUNDS[size], warmup_rounds=1)


def _combined(impl: Impl, path: Path, n_entries: int) -> str:
    target = str(path / 'combined.msg')
    entries = (
        impl.package.FileInfo(None, f'entry_{i}', obj=_nomad_entry('small')['entry_id'])
        for i in range(n_entries)
    )
    impl.package.combine(target, entries, fs=LocalFileSystem(), backend='rust')
    return target


def test_nomad_combine(impl, group, tmp_path):
    """Pack 1000 small entries into a published archive (`combine_archive`)."""
    _nomad(impl)
    group.pedantic(_combined, args=(impl, tmp_path, 1000), rounds=5, warmup_rounds=1)


def test_nomad_read_from_combined(impl, group, tmp_path):
    """Read 100 entries of a 1000-entry combined archive at their TOC offsets."""
    _nomad(impl)
    target = _combined(impl, tmp_path, 1000)
    with impl.reader.LazyReader(target) as reader:
        names = random.Random(3).sample(list(reader.keys()), 100)
    import msgspec

    raw = Path(target).read_bytes()
    toc_start = msgspec.msgpack.decode(raw[30:40].lstrip(b'\0'))
    toc_size = msgspec.msgpack.decode(raw[40:50].lstrip(b'\0'))
    offsets = msgspec.msgpack.decode(raw[50 + toc_start : 50 + toc_start + toc_size])[
        't'
    ]

    def read():
        with open(target, 'rb') as f:
            for name in names:
                f.seek(50 + offsets[name])
                with impl.reader.LazyReader(f, from_combined=True) as reader:
                    reader['metadata']['entry_id']

    group.pedantic(read, rounds=20, warmup_rounds=2)
