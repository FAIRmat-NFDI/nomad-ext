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

//! Native helpers for `nomad_ext.archive`: the lazy-loadable msgpack archive format.

mod msgpack;
mod utility;

use pyo3::prelude::*;

/// Register the `archive` submodule on the parent `_core` module.
pub fn register(parent: &Bound<'_, PyModule>) -> PyResult<()> {
    let module = PyModule::new(parent.py(), "archive")?;
    module.add_function(wrap_pyfunction!(msgpack::dump_msgpack, &module)?)?;
    parent.add_submodule(&module)?;
    Ok(())
}
