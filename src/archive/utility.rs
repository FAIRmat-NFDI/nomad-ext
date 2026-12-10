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

use pyo3::prelude::*;
use pyo3::types::PyTuple;
use pyo3::{Py, PyAny, PyErr};
use std::collections::VecDeque;

pub const HEADER_FIELD_LEN: usize = 10;
pub const HEADER_TOTAL_LEN: usize = 2 * HEADER_FIELD_LEN;

pub fn to_py(e: impl std::fmt::Display) -> PyErr {
    PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string())
}

/// Build the error reported for unsupported Python types.
///
/// A `PyErr` owns a Python exception object, so constructing it allocates. Callers on the
/// hot serialization path must invoke this lazily (only when a type is actually
/// unsupported); creating it eagerly adds one heap allocation per primitive node.
#[inline]
pub fn unsupported_type() -> PyErr {
    PyErr::new::<pyo3::exceptions::PyTypeError, _>("Unsupported type.")
}

pub enum LazyTOC {
    Leaf {
        pos: [u64; 2],
    },
    Blocked {
        blocks: Vec<(u64, u64, u64)>,
    },
    Normal {
        pos: [u64; 2],
        container: LazyContainer,
    },
}

pub enum LazyContainer {
    Map(Vec<(Py<PyAny>, LazyTOC)>),
    Array(Vec<LazyTOC>),
}

impl LazyTOC {
    pub fn is_trivial(&self, threshold: u64) -> bool {
        matches!(self, LazyTOC::Leaf { pos } if (pos[1] - pos[0]) <= threshold)
    }
}

pub fn build_tree(
    start_pos: u64,
    end_pos: u64,
    all_trivial: bool,
    children: LazyContainer,
    small_obj_threshold: u64,
) -> LazyTOC {
    if end_pos < small_obj_threshold + start_pos {
        return LazyTOC::Leaf {
            pos: [start_pos, end_pos],
        };
    }

    if !all_trivial {
        return LazyTOC::Normal {
            pos: [start_pos, end_pos],
            container: children,
        };
    }

    if let LazyContainer::Array(ref items) = children {
        let mut blocks = Vec::new();
        let mut count = 0u64;
        let mut size = 0u64;
        let mut block_start = 0u64;

        for (index, item) in items.iter().enumerate() {
            if let LazyTOC::Leaf { pos } = item {
                if count == 0 {
                    block_start = pos[0];
                }
                count += 1;
                size += pos[1] - pos[0];
                if size >= small_obj_threshold || index + 1 == items.len() {
                    blocks.push((count, block_start, pos[1]));
                    count = 0;
                    size = 0;
                }
            }
        }

        if blocks.len() > 1 {
            return LazyTOC::Blocked { blocks };
        }
    }

    LazyTOC::Leaf {
        pos: [start_pos, end_pos],
    }
}

pub fn map_to_deque<'py>(
    obj: &Bound<'py, PyAny>,
) -> PyResult<VecDeque<(Bound<'py, PyAny>, Bound<'py, PyAny>)>> {
    obj.call_method0("items")?
        .try_iter()?
        .map(|res| {
            let item = res?;
            let tuple = item.cast::<PyTuple>()?;
            Ok((tuple.get_item(0)?, tuple.get_item(1)?))
        })
        .collect()
}
