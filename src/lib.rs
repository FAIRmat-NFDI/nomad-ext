//
// Copyright The NOMAD Authors.
//
// This file is part of NOMAD. See https://nomad-lab.eu for further info.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//

//! Native extension module `nomad_ext._core`.
//!
//! Each domain (for example `archive`) lives in its own Rust module and is exposed
//! as a submodule of `_core`. Python code accesses it via attribute access, e.g.
//! `from nomad_ext import _core; _core.archive.dump_msgpack(...)`.

mod archive;

use pyo3::prelude::*;

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    archive::register(m)?;
    Ok(())
}
