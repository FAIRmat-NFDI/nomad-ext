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

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from nomad_ext.archive import dump
from nomad_ext.archive.codec import MsgspecCodec, acquire_codec
from nomad_ext.archive.config import config


def _find_item_size(packer, threshold: int) -> int:
    """Find the bytes length so that ``[bytes]`` encodes to exactly ``threshold``."""
    codec = acquire_codec(packer)
    # A single-element array uses a one-byte array header.
    for size in range(threshold):
        if 1 + len(codec.encode(b'x' * size)) == threshold:
            return size
    raise AssertionError(f'cannot build an item of exactly {threshold} bytes')


def _assert_identical_bytes(tmp_path, data, packer):
    python_path = tmp_path / 'python.msg'
    rust_path = tmp_path / 'rust.msg'
    dump(str(python_path), data, backend='python', packer=packer)
    dump(str(rust_path), data, backend='rust', packer=packer)

    assert python_path.read_bytes() == rust_path.read_bytes()


@pytest.mark.parametrize('packer', [MsgspecCodec()], ids=['msgspec'])
@pytest.mark.parametrize('threshold', [64, 256])
def test_leaf_threshold_boundary_parity(tmp_path, monkeypatch, packer, threshold):
    """A container of exactly the threshold size must not be a leaf."""
    monkeypatch.setattr(config, 'small_obj_optimization_threshold', threshold)
    monkeypatch.setattr(config, 'trivial_size', min(20, threshold))

    item_size = _find_item_size(packer, threshold)
    data = [b'x' * item_size]

    # The encoded object (one-byte array header plus the item) is exactly the
    # size of the threshold, which is the boundary under test.
    assert 1 + len(acquire_codec(packer).encode(b'x' * item_size)) == threshold

    _assert_identical_bytes(tmp_path, data, packer)


@pytest.mark.parametrize('packer', [MsgspecCodec()], ids=['msgspec'])
@pytest.mark.parametrize('threshold', [64, 256])
def test_block_threshold_boundary_parity(tmp_path, monkeypatch, packer, threshold):
    """Block boundaries must agree when a block is exactly the threshold size."""
    monkeypatch.setattr(config, 'small_obj_optimization_threshold', threshold)
    monkeypatch.setattr(config, 'trivial_size', min(20, threshold))

    # Values below 128 are encoded as one-byte positive fixints, so the first
    # block reaches the threshold exactly after ``threshold`` items.
    data = list(range(threshold + 6))

    _assert_identical_bytes(tmp_path, data, packer)


@pytest.mark.parametrize('packer', [MsgspecCodec()], ids=['msgspec'])
def test_small_object_parity_across_thresholds(tmp_path, monkeypatch, packer):
    """Objects just around the thresholds must be encoded identically."""
    monkeypatch.setattr(config, 'small_obj_optimization_threshold', 64)
    monkeypatch.setattr(config, 'trivial_size', 20)

    for item_size in range(0, 65):
        data = [b'x' * item_size]
        _assert_identical_bytes(tmp_path, data, packer)

    for count in range(0, 70):
        _assert_identical_bytes(tmp_path, list(range(count)), packer)


json_values = st.recursive(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(min_value=-(2**63), max_value=2**64 - 1),
        st.floats(allow_nan=True, allow_infinity=True),
        st.text(max_size=40),
        st.binary(max_size=40),
        st.lists(st.floats(allow_nan=False), max_size=300),
    ),
    lambda children: st.one_of(
        st.lists(children, max_size=10),
        st.dictionaries(st.text(max_size=10), children, max_size=10),
    ),
    max_leaves=100,
)


@settings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))
@given(
    data=st.dictionaries(st.text(min_size=1, max_size=10), json_values, min_size=1),
    threshold=st.sampled_from([16, 64, 256, 4096]),
    trivial_size=st.sampled_from([1, 20]),
)
def test_random_json_parity(tmp_path_factory, data, threshold, trivial_size):
    """The Python and Rust writers produce identical bytes for random JSON-like data."""
    tmp_path = tmp_path_factory.mktemp('parity')
    config.small_obj_optimization_threshold = threshold
    config.trivial_size = trivial_size
    _assert_identical_bytes(tmp_path, data, None)


@pytest.mark.parametrize('value', [2**64, -(2**63) - 1, object()])
@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_unsupported_values_raise(tmp_path, backend, value):
    """Both writers reject values that msgpack cannot represent."""
    with pytest.raises((TypeError, OverflowError)):
        dump(str(tmp_path / 'archive.msg'), {'value': value}, backend=backend)
