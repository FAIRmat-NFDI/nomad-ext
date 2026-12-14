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
Fixtures for the archive benchmarks.

Every benchmark runs once per implementation (`impl`): `nomad_ext`, and `msglc` if it
is installed, so that pytest-benchmark reports both side by side in one group. The
benchmarks are not part of the test suite (`testpaths`); run them explicitly:

    uv run --with 'msglc[msgspec]==261027' pytest benchmarks

Add `--repodata` to include the benchmarks on conda-forge's `repodata.json`, which is
downloaded once and cached in the pytest cache directory.
"""

from __future__ import annotations

import importlib
import json
import random
import sys
from dataclasses import dataclass, fields
from types import ModuleType
from urllib.request import urlopen

import pytest

from tests.archive.generate import generate_random_json

REPODATA_URL = 'https://conda.anaconda.org/conda-forge/noarch/repodata.json'


@dataclass
class Impl:
    """One implementation of the archive format, with a uniform API for benchmarks."""

    name: str
    package: ModuleType
    config_module: ModuleType
    reader: ModuleType
    writer: ModuleType
    codec: ModuleType

    @property
    def config(self):
        return self.config_module.config

    def configure(self, **kwargs):
        """Call the implementation's `configure()`, ignoring settings it lacks."""
        if self.name == 'msglc':
            kwargs.setdefault('has_numpy', False)
        self.config_module.configure(**kwargs)

    def legacy_magic(self) -> bytes:
        return b'msglc-2024'.rjust(30, b'\0')


def _load(name: str) -> Impl:
    base = 'nomad_ext.archive' if name == 'nomad_ext' else 'msglc'
    package = importlib.import_module(base)
    for sub in ('config', 'reader', 'writer', 'codec'):
        importlib.import_module(f'{base}.{sub}')
    # `package.config` is the re-exported `Config` object, not the submodule
    return Impl(
        name=name,
        package=package,
        config_module=sys.modules[f'{base}.config'],
        reader=sys.modules[f'{base}.reader'],
        writer=sys.modules[f'{base}.writer'],
        codec=sys.modules[f'{base}.codec'],
    )


def pytest_addoption(parser):
    parser.addoption(
        '--repodata',
        action='store_true',
        help=f'include benchmarks on {REPODATA_URL} (downloaded once, then cached)',
    )


@pytest.fixture(params=['nomad_ext', 'msglc'])
def impl(request) -> Impl:
    """
    The implementation under test; `msglc` is skipped when it is not installed.

    Function scope keeps the two implementations of one benchmark next to each other.
    A session scope would make pytest run every `nomad_ext` benchmark before every
    `msglc` one, which then run with more session data in memory.
    """
    if request.param == 'msglc':
        pytest.importorskip('msglc')
    return _load(request.param)


@pytest.fixture(autouse=True)
def isolate_config(request):
    """Restore the global config and magic of every loaded implementation."""
    loaded = [_load(n) for n in ('nomad_ext', 'msglc') if _importable(n)]
    saved = [
        (
            i,
            {f.name: getattr(i.config, f.name) for f in fields(i.config)},
            i.writer.LazyWriter.magic,
        )
        for i in loaded
    ]
    for i in loaded:
        # NOMAD's setting; with True, every reader and writer exit runs a full
        # gc.collect(), whose cost depends on the heap rather than on the library
        i.configure(disable_gc=False)
        # both write the same bytes, so the comparison is like for like
        i.writer.LazyWriter.set_magic(i.legacy_magic())
    yield
    for i, values, magic in saved:
        for name, value in values.items():
            setattr(i.config, name, value)
        i.writer.LazyWriter.magic = magic


def _importable(name: str) -> bool:
    try:
        importlib.import_module('nomad_ext.archive' if name == 'nomad_ext' else 'msglc')
    except ImportError:
        return False
    return True


@pytest.fixture
def group(benchmark, request):
    """Group results by test and parameters except `impl`, so both implementations line up."""
    callspec = getattr(request.node, 'callspec', None)
    params = {
        k: v for k, v in (callspec.params.items() if callspec else []) if k != 'impl'
    }
    label = ','.join(
        f'{k}={getattr(v, "__name__", v)}' for k, v in sorted(params.items())
    )
    benchmark.group = f'{request.node.originalname}[{label}]'
    return benchmark


@pytest.fixture(scope='session')
def random_huge_data() -> dict:
    random.seed(62352)
    return {'id': generate_random_json(6, 8)}


@pytest.fixture(scope='session')
def random_medium_data() -> dict:
    random.seed(62353)
    return {'id': generate_random_json(5, 10)}


@pytest.fixture(scope='session')
def repo_data(request) -> dict:
    if not request.config.getoption('--repodata'):
        pytest.skip('needs --repodata')
    cache = request.config.cache
    path = cache.mkdir('nomad_ext_benchmarks') / 'repodata.json'
    if not path.exists():
        with urlopen(REPODATA_URL) as response:  # noqa: S310 (fixed https URL)
            path.write_bytes(response.read())
    return json.loads(path.read_text())
