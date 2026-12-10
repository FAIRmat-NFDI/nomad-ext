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
Generate golden archive fixtures with the original `msglc` library.

The fixtures pin the on-disk format: `test_format_compat.py` checks that
`nomad_ext.archive` reads them and writes byte-identical files. Regenerate only
when the format is intentionally changed, using the msglc release NOMAD used
before the migration:

    uv venv /tmp/msglc-venv
    uv pip install --python /tmp/msglc-venv 'msglc[msgspec]==261027'
    /tmp/msglc-venv/bin/python -I tests/archive/data/generate_fixtures.py tests/archive/data

This script deliberately does not import `nomad_ext`.
"""

import json
import random
import sys
from pathlib import Path
from typing import Any

# Settings shared with test_format_compat.py; keep both in sync.
THRESHOLDS = (256, 4096)
COMMON_SETTINGS: dict[str, Any] = {
    'trivial_size': 20,
    'has_set': False,
    'has_tuple': False,
}
SEED = 20261209
ENTRY_IDS = ('entry_a', 'entry_b', 'entry_c')


def make_value(rng: random.Random, depth: int):
    """Return a deterministic JSON value mixing nested dicts, lists and primitives."""
    if depth == 0:
        return rng.choice(
            [
                rng.randint(-(2**40), 2**40),
                rng.random() * 1e6,
                rng.choice([True, False, None]),
                ''.join(
                    rng.choices('abcdefghijklmnopqrstuvwxyz', k=rng.randint(1, 12))
                ),
            ]
        )
    seed = rng.random()
    if seed < 0.15:
        # numerical list, triggers the blocked TOC layout for large thresholds
        return [rng.random() for _ in range(rng.randint(30, 150))]
    if seed < 0.6:
        return {
            f'key_{i}': make_value(rng, depth - 1) for i in range(rng.randint(1, 6))
        }
    return [make_value(rng, depth - 1) for _ in range(rng.randint(1, 6))]


def make_input() -> dict:
    """Return the deterministic input object (one archive per entry id)."""
    rng = random.Random(SEED)
    return {entry_id: {'data': make_value(rng, 4)} for entry_id in ENTRY_IDS}


def main(out_dir: Path) -> None:
    from msglc import FileInfo, combine, dump
    from msglc.codec import CBORCodec
    from msglc.config import configure

    out_dir.mkdir(parents=True, exist_ok=True)
    data = make_input()
    (out_dir / 'input.json').write_text(json.dumps(data, indent=1))
    # round-trip through JSON so the fixtures match what the tests load
    data = json.loads((out_dir / 'input.json').read_text())

    for threshold in THRESHOLDS:
        configure(small_obj_optimization_threshold=threshold, **COMMON_SETTINGS)
        dump(str(out_dir / f'python_{threshold}.msg'), data, backend='python')
        dump(str(out_dir / f'rust_{threshold}.msg'), data, backend='rust')
        dump(
            str(out_dir / f'cbor_{threshold}.msg'),
            data,
            backend='python',
            packer=CBORCodec,
        )
        combine(
            str(out_dir / f'combined_{threshold}.msg'),
            [FileInfo(None, entry_id, obj=data[entry_id]) for entry_id in ENTRY_IDS],
            backend='rust',
        )


if __name__ == '__main__':
    main(Path(sys.argv[1]))
