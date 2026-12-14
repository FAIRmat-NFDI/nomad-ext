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

import hashlib
import io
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


# Settings NOMAD passes to `configure()` (nomad.config.models.config.Archive.initialize,
# with the defaults of nomad.config.defaults.yaml).
NOMAD_SETTINGS: dict[str, Any] = {
    'small_obj_optimization_threshold': 4 * 2**20,
    'write_buffer_size': 2**20,
    'read_buffer_size': 2**20,
    'fast_loading': True,
    'fast_loading_threshold': 0.6,
    'trivial_size': 20,
    'copy_chunk_size': 16 * 2**20,
    'disable_gc': False,
    'has_set': False,
    'has_tuple': False,
}

INT_EDGES = [
    0, 1, 127, 128, 255, 256, 65535, 65536, 2**31 - 1, 2**31, 2**32 - 1, 2**32,
    2**63 - 1, 2**63, 2**64 - 1, -1, -31, -32, -33, -127, -128, -129, -32768,
    -32769, -(2**31), -(2**31) - 1, -(2**63),
]  # fmt: skip
FLOAT_EDGES = [
    0.0, -0.0, 1.5, 0.1, float('nan'), float('inf'), float('-inf'), 5e-324,
    1.7976931348623157e308,
]  # fmt: skip


def nomad_entry(seed: int, n_calcs: int, array_len: int) -> dict:
    """
    Return a deterministic dict shaped like a NOMAD entry archive.

    It has metadata, results with a density of states of `array_len` points and a run
    with `n_calcs` calculations (forces, stress, eigenvalues, SCF steps). The numerical
    arrays dominate the size, as in real archives.

    The values must be identical on every platform, because the golden digests are
    checked on all of them. Only `random()`, `uniform()`, `randint()` and `choices()`
    are used: they need nothing but basic float arithmetic. `gauss()` and the other
    distributions call `math.log`/`math.cos`, whose results differ in the last bit
    between C math libraries (glibc, musl, macOS, Windows).
    """
    rng = random.Random(seed)

    def token(k: int = 8) -> str:
        return ''.join(rng.choices('abcdefghijklmnopqrstuvwxyz_', k=k))

    def matrix(rows: int, cols: int, scale: float) -> list:
        return [[rng.uniform(-scale, scale) for _ in range(cols)] for _ in range(rows)]

    n_eigen = max(array_len // 20, 1)
    return {
        'metadata': {
            'entry_id': token(28),
            'upload_id': token(22),
            'mainfile': f'{token()}/{token()}/vasprun.xml',
            'authors': [{'name': token(), 'affiliation': token(20)} for _ in range(3)],
            'quantities': [f'run.calculation.{token()}' for _ in range(200)],
            'published': True,
        },
        'results': {
            'material': {
                'elements': ['Si', 'O'],
                'chemical_formula_hill': 'O2Si',
                'symmetry': {'space_group_number': 154, 'crystal_system': 'trigonal'},
            },
            'properties': {
                'electronic': {
                    'dos_electronic': [
                        {
                            'energies': [
                                rng.uniform(-20, 20) for _ in range(array_len)
                            ],
                            'total': [
                                {'value': [rng.random() for _ in range(array_len)]}
                            ],
                        }
                    ]
                }
            },
        },
        'run': [
            {
                'program': {'name': 'VASP', 'version': '5.4.4'},
                'calculation': [
                    {
                        'energy': {'total': {'value': rng.uniform(-1e-17, 0)}},
                        'forces': {'total': {'value': matrix(9, 3, 1e-9)}},
                        'stress': {'total': {'value': matrix(3, 3, 1e9)}},
                        'eigenvalues': [
                            {
                                'energies': [matrix(4, n_eigen, 1e-18)],
                                'kpoints': matrix(4, 3, 1.0),
                            }
                        ],
                        'scf_iteration': [
                            {'energy': {'total': {'value': rng.random()}}}
                            for _ in range(rng.randint(5, 30))
                        ],
                    }
                    for _ in range(n_calcs)
                ],
            }
        ],
    }


def make_edge_input() -> dict:
    """Return an object with the edge cases of every msgpack type the writer emits."""

    def deep(n: int):
        obj: Any = 'leaf'
        for i in range(n):
            obj = {'k': obj, 'i': i} if i % 2 else [obj, i]
        return obj

    return {
        'ints': INT_EDGES,
        'floats': FLOAT_EDGES,
        'strs': [
            '',
            'a',
            'ä',
            '日本語',
            '\x00',
            '🎉' * 10,
            *('x' * n for n in (31, 32, 255, 256, 65535, 65536)),
        ],  # fmt: skip
        'bins': [b'', b'\x00', b'x' * 255, b'x' * 256, b'x' * 65536],
        'atoms': [True, False, None, 1, 0],
        'empty': {'d': {}, 'l': [], 's': '', 'nested': [[], {}, [[]], {'a': {}}]},
        'unicode_keys': {'ä': {'日本': 1, '': 2, '\x00': 3}},
        'deep': deep(100),
        'wide_list': list(range(5000)),
        'wide_dict': {f'k{i}': i for i in range(1000)},
        'float_list': [i * 0.5 for i in range(20000)],
    }


# Golden cases stored as sha256 digests in `golden_digests.json`. The inputs are
# regenerated at test time, so large archives need not be checked in.
DIGEST_CASES: dict[str, tuple[dict[str, Any], Any]] = {
    # > 4 MiB numerical lists: blocked TOC layout under NOMAD's threshold
    'nomad_large': (
        NOMAD_SETTINGS,
        lambda: {'entry_id': nomad_entry(SEED, 2, 500_000)},
    ),
    'nomad_small_threshold': (
        NOMAD_SETTINGS | {'small_obj_optimization_threshold': 256},
        lambda: {'entry_id': nomad_entry(SEED, 5, 2000)},
    ),
    'edge_nomad': (NOMAD_SETTINGS, make_edge_input),
    'edge_small_threshold': (
        NOMAD_SETTINGS | {'small_obj_optimization_threshold': 64},
        make_edge_input,
    ),
}
DIGEST_KINDS = ('python', 'rust', 'cbor', 'combined', 'combined_buffers')


def write_kind(api: dict[str, Any], kind: str, data: dict, path: Path) -> bytes:
    """
    Write `data` to `path` the way the golden case `kind` prescribes and return the bytes.

    `api` holds `dump`, `combine`, `FileInfo` and `CBORCodec` of the library under test,
    so that msglc (generation) and nomad_ext (tests) run the same code.
    """
    dump, combine, file_info = api['dump'], api['combine'], api['FileInfo']
    if kind in ('python', 'rust'):
        dump(str(path), data, backend=kind)
    elif kind == 'cbor':
        dump(str(path), data, backend='python', packer=api['CBORCodec'])
    elif kind == 'combined':
        combine(
            str(path),
            [file_info(None, key, obj=value) for key, value in data.items()],
            backend='rust',
        )
    elif kind == 'combined_buffers':
        children = []
        for key, value in data.items():
            buffer = io.BytesIO()
            dump(buffer, value)
            buffer.seek(0)
            children.append(file_info(buffer, key))
        combine(str(path), children, backend='rust')
    else:
        raise ValueError(kind)
    return path.read_bytes()


def input_digest(data: Any) -> str:
    """Return the sha256 of a digest case's input, to tell input drift from writer bugs."""
    import msgspec

    return hashlib.sha256(msgspec.msgpack.encode(data)).hexdigest()


def main_digests(out_dir: Path) -> None:
    """Write `golden_digests.json` with the msglc output digests of `DIGEST_CASES`."""
    import tempfile

    from msglc import FileInfo, combine, dump
    from msglc.codec import CBORCodec
    from msglc.config import configure

    api = {
        'dump': dump,
        'combine': combine,
        'FileInfo': FileInfo,
        'CBORCodec': CBORCodec,
    }
    digests = {}
    with tempfile.TemporaryDirectory() as tmp:
        for case, (settings, make) in DIGEST_CASES.items():
            configure(**settings)
            data = make()
            digests[f'{case}/input'] = input_digest(data)
            for kind in DIGEST_KINDS:
                output = write_kind(api, kind, data, Path(tmp) / f'{case}_{kind}.msg')
                digests[f'{case}/{kind}'] = hashlib.sha256(output).hexdigest()
    (out_dir / 'golden_digests.json').write_text(json.dumps(digests, indent=1) + '\n')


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
    main_digests(Path(sys.argv[1]))
