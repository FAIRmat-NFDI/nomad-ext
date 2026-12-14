# nomad-ext

Performance-critical extensions for NOMAD implemented in Rust. The `nomad-lab` Python package depends on it. Plugin authors normally use these utilities through `nomad` and don't need to import `nomad_ext` themselves.

```sh
pip install nomad-ext
```

Wheels are published for Linux (glibc and musl), macOS and Windows, each for x86_64 and arm64. They cover every CPython ≥ 3.11 (abi3), free-threaded CPython 3.14 (cp314t) and every CPython ≥ 3.15, free-threaded or not (abi3t).

## Contents

| Module               | Description                                                                 |
| -------------------- | --------------------------------------------------------------------------- |
| `nomad_ext.archive` | The lazy-loadable msgpack archive format used by NOMAD to store entry archives (`LazyReader`, `LazyWriter`, `combine`, `dump`, ...). |

The subpackages mirror the structure of the `nomad` package.

### `nomad_ext.archive`

```python
from nomad_ext.archive import dump, LazyReader

dump('archive.msg', {'run': [{'program': {'name': 'VASP'}}]}, backend='rust')

with LazyReader('archive.msg') as reader:
    print(reader['run'][0]['program']['name'])  # only the needed bytes are read
```

New archives start with the magic bytes `nomad-archive-v3` (`ARCHIVE_MAGIC`). Archives written by msglc start with `msglc-2024` (`LEGACY_ARCHIVE_MAGIC`) and can still be read. To write archives that msglc can read, call `configure(magic=LEGACY_ARCHIVE_MAGIC)`. Apart from the magic, the files are identical.

## Development

Requirements: a Rust toolchain ([rustup](https://rustup.rs)) and [uv](https://docs.astral.sh/uv/).

```sh
uv sync                    # builds the extension and installs dev dependencies
uv run pytest              # run the tests
uv run ruff check && uv run ruff format --check && uv run ty check
cargo fmt --check && cargo clippy --all-targets -- -D warnings
```

After changing Rust code, run `uv sync --reinstall-package nomad-ext` (or `uv run maturin develop`) to rebuild the extension.

The S3 tests are skipped unless an S3-compatible endpoint is configured:

```sh
docker run --rm -p 8333:8333 -e AWS_ACCESS_KEY_ID=nomadext \
    -e AWS_SECRET_ACCESS_KEY=nomadext chrislusf/seaweedfs server -s3
NOMAD_EXT_S3_ENDPOINT=http://localhost:8333 uv run pytest -m s3
```

The benchmarks in `benchmarks/` are not part of the test suite. Each one runs for
nomad-ext and, if it is installed, msglc, so pytest-benchmark shows both side by side:

```sh
uv run --with 'msglc[msgspec]==261027' pytest benchmarks --benchmark-group-by=group
```

Add `--repodata` to include the benchmarks on conda-forge's `repodata.json` (200 MB,
downloaded once into the pytest cache). Compare against a release build of nomad-ext.

To use a local checkout of nomad-ext in a nomad-lab environment, install it in editable mode, e.g. `uv pip install -e ../nomad-ext`.

## Releasing

The version lives in `Cargo.toml` (`[package] version`). To release:

1. Bump the version, merge the change to `main` and wait for CI to pass. Optionally, start the `Build` workflow (`build.yml`) by hand first to check that the wheels build and pass the tests on every platform.
2. Tag the commit on `main` with `vX.Y.Z` and push the tag.

The `Release` workflow (`release.yml`) then:

1. Checks that the tag is on `main` and matches `Cargo.toml`, and that the lock files are up to date;
2. Builds and tests the wheels and the sdist (`build.yml`);
3. Uploads them to PyPI;
4. Creates the GitHub release.

Every job can be re-run.

PyPI accepts the upload through trusted publishing. The trusted publisher on PyPI is configured with owner `FAIRmat-NFDI`, repository `nomad-ext`, workflow `release.yml` and environment `pypi`. Renaming the workflow file or the environment breaks publishing.