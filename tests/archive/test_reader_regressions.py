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

import pickle
import signal

import pytest

from nomad_ext.archive import dump
from nomad_ext.archive.config import config
from nomad_ext.archive.reader import LazyList, LazyReader, LazyStats


@pytest.mark.parametrize('cached', [True, False])
@pytest.mark.parametrize('threshold', [10, 64])
def test_negative_index_on_blocked_list(tmp_path, monkeypatch, cached, threshold):
    """Negative indices must also work for block-indexed (trivial) lists."""
    monkeypatch.setattr(config, 'small_obj_optimization_threshold', threshold)
    monkeypatch.setattr(config, 'trivial_size', min(10, threshold))

    data = list(range(200))
    path = tmp_path / 'blocked.msg'
    dump(str(path), data)

    with LazyReader(str(path), cached=cached) as reader:
        # A small threshold turns this list into a blocked lazy list.
        assert isinstance(reader.unwrap(), LazyList)

        for index in (-1, -5, -20, -70, -len(data)):
            assert reader[index] == data[index]
            assert reader[str(index)] == data[index]
            assert reader.read(str(index)) == data[index]

        # Reading negative indices must not corrupt the cache / block lookup.
        assert reader[0] == data[0]
        assert reader[100] == data[100]
        assert reader.to_obj() == data


@pytest.mark.skipif(
    not hasattr(signal, 'SIGALRM'), reason='requires a POSIX signal implementation'
)
def test_slice_of_empty_list_is_empty(tmp_path):
    """A string slice of an empty list must not loop forever."""

    def _timeout(*_):
        raise TimeoutError('string slice of an empty list did not terminate')

    path = tmp_path / 'empty.msg'
    dump(str(path), [])

    old_handler = signal.signal(signal.SIGALRM, _timeout)
    signal.setitimer(signal.ITIMER_REAL, 2)
    try:
        with LazyReader(str(path)) as reader:
            assert reader.read(':') == []
            assert reader.read('0:') == []
            assert reader.read('::-1') == []
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)


@pytest.mark.parametrize(
    'payload',
    [
        b'multiarray',
        b'multiarray-not-a-pickle',
        b'multiarray' + b'x' * 100,
        b'\x80multiarray-not-a-pickle',
    ],
)
def test_bytes_that_resemble_numpy_pickles_roundtrip(tmp_path, payload):
    """Arbitrary bytes must not be passed to pickle just because of their content."""
    path = tmp_path / 'bytes.msg'
    dump(str(path), payload)

    with LazyReader(str(path)) as reader:
        assert reader.to_obj() == payload


class _PickleSideEffect:
    """Unpickling an instance of this class sets a module level flag."""

    def __reduce__(self):
        return (_mark_unpickled, ())


_UNPICKLED: list[bool] = []


def _mark_unpickled():
    _UNPICKLED.append(True)
    return 'unpickled'


def test_crafted_pickle_payload_is_never_unpickled(tmp_path, monkeypatch):
    """
    A binary value that looks like a pickled numpy array must be returned as raw bytes.

    msglc used to call `pickle.loads` on such values, allowing code execution from
    crafted archives.
    """
    # Force the dictionary to be lazy so that the per-child read path is used.
    monkeypatch.setattr(config, 'small_obj_optimization_threshold', 32)
    monkeypatch.setattr(config, 'trivial_size', 20)

    # a valid pickle that matches the old numpy heuristic and has a side effect
    payload = pickle.dumps(('multiarray', _PickleSideEffect()), protocol=2)
    assert payload.startswith(b'\x80') and b'multiarray' in payload[:40]
    _UNPICKLED.clear()
    pickle.loads(payload)
    assert _UNPICKLED, 'payload must be effective for this test to be meaningful'

    path = tmp_path / 'crafted.msg'
    dump(str(path), {'blob': payload, 'padding': 'x' * 64})

    _UNPICKLED.clear()
    with LazyReader(str(path)) as reader:
        assert reader['blob'] == payload
    assert not _UNPICKLED


def test_lazy_stats_without_reads():
    stats = LazyStats()

    assert stats.bytes_per_call() == 0
    assert '0 calls' in str(stats)


@pytest.mark.parametrize('cached', [True, False])
def test_nested_iteration_is_independent(tmp_path, monkeypatch, cached):
    """Iterating a lazy list must not disturb another active iteration."""
    monkeypatch.setattr(config, 'small_obj_optimization_threshold', 16)
    monkeypatch.setattr(config, 'trivial_size', 10)

    data = list(range(200))
    path = tmp_path / 'iteration.msg'
    dump(str(path), data)

    with LazyReader(str(path), cached=cached) as reader:
        container = reader.unwrap()
        assert isinstance(container, LazyList)

        outer = []
        for value in container:
            if len(outer) < 3:
                assert list(container) == data
            outer.append(value)

        assert outer == data
