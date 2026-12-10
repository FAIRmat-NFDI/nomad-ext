# AGENTS

## Before committing or pushing

Run the following from the repository root, fix any failures, and rerun:

- `cargo fmt --check` and `cargo clippy --all-targets -- -D warnings`
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy python tests`
- `uv run pytest`

## Layout

This is a [maturin](https://www.maturin.rs) mixed Rust/Python project that builds a
single native extension, `nomad_ext._core`.

```
src/lib.rs               # #[pymodule] _core; registers one submodule per domain
src/<domain>/mod.rs      # `register()` adds the `<domain>` submodule to `_core`
python/nomad_ext/<domain>/   # Python API of the domain
python/nomad_ext/_core.pyi   # type stubs for everything exported by the extension
tests/<domain>/          # tests of the domain
```

To add a new domain `X`:

1. Create `src/X/mod.rs` with a `pub fn register(parent: &Bound<'_, PyModule>)`
   that creates the `X` submodule, and call it from `src/lib.rs`.
2. Create `python/nomad_ext/X/` with the Python API. Access native code through
   attribute access (`from nomad_ext import _core; _core.X.func(...)`).
   `import nomad_ext._core.X` does not work for PyO3 submodules.
3. Add stubs for the new functions to `python/nomad_ext/_core.pyi`.
4. Add tests under `tests/X/`.

Mirror the module structure of the `nomad` package where that makes sense
(`nomad.archive` ↔ `nomad_ext.archive`).

## Archive format compatibility

- `nomad_ext.archive` must keep reading archives written by msglc. NOMAD
  deployments store millions of them. With `configure(magic=LEGACY_ARCHIVE_MAGIC)`
  it must write archives that are byte-identical to those of msglc.
- New archives start with `ARCHIVE_MAGIC` (`nomad-archive-v3`). msglc archives start
  with `LEGACY_ARCHIVE_MAGIC` (`msglc-2024`). Both are defined in
  `python/nomad_ext/archive/writer.py` and listed in `SUPPORTED_MAGICS`.
- Never change `LEGACY_ARCHIVE_MAGIC` or `ARCHIVE_MAGIC`, and never drop either from
  `SUPPORTED_MAGICS`. A format change gets a new magic of the same length.
- Never change the header or TOC layout.
- The Python and Rust writers must produce identical bytes
  (`tests/archive/test_rust_parity.py`).
- The golden fixtures in `tests/archive/data/` (`test_format_compat.py`) must keep
  passing. Regenerate them only for an intentional format change.
- Treat archives as untrusted input. Never deserialize them with `pickle` or
  similar.

## Documentation

Add docstrings to public functions, methods and properties. Describe what callers
can expect, including non-obvious return values, side effects and exceptions.

## Temporary files

Pass `dir=config.tmp_dir` to every `tempfile` call, so that applications such as
NOMAD control where temporary files are written.

## Dependencies

Pin Rust dependencies to explicit versions and commit `Cargo.lock`. Keep Python
runtime dependencies minimal. They are installed into every NOMAD deployment.
