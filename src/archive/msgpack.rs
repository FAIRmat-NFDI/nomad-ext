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

use super::utility::{
    HEADER_FIELD_LEN, HEADER_TOTAL_LEN, LazyContainer, LazyTOC, build_tree, map_to_deque, to_py,
    unsupported_type,
};
use pyo3::prelude::*;
use pyo3::types::{PyAny, PyBytes, PyDict, PyList, PySet, PyTuple};
use std::collections::VecDeque;
use std::fs::File;
use std::io::{BufWriter, Seek, Write};

// Compared to the standard `msgpack` specification, we do not support `ext` types and timestamps.
// They are not part of json specification anyway.
// Both can be converted to bytes in advance.
// One shall note that raw bytes are not supported by json specification as well.
fn write_primitive<W: Write>(obj: &Bound<'_, PyAny>, out: &mut W) -> PyResult<()> {
    if obj.is_none() {
        rmp::encode::write_nil(out).map_err(to_py)?;
    } else if let Ok(value) = obj.cast::<pyo3::types::PyBool>() {
        rmp::encode::write_bool(out, value.is_true()).map_err(to_py)?;
    } else if let Ok(value) = obj.cast::<pyo3::types::PyFloat>() {
        rmp::encode::write_f64(out, value.value()).map_err(to_py)?;
    } else if obj.is_instance_of::<pyo3::types::PyInt>() {
        if let Ok(value) = obj.extract::<i64>() {
            rmp::encode::write_sint(out, value).map_err(to_py)?;
        } else if let Ok(value) = obj.extract::<u64>() {
            rmp::encode::write_uint(out, value).map_err(to_py)?;
        } else {
            return Err(unsupported_type());
        }
    } else if let Ok(value) = obj.cast::<PyBytes>() {
        rmp::encode::write_bin(out, value.as_bytes()).map_err(to_py)?;
    } else if let Ok(value) = obj.cast::<pyo3::types::PyByteArray>() {
        let bytes = value.to_vec();
        rmp::encode::write_bin(out, &bytes).map_err(to_py)?;
    } else if obj.cast::<pyo3::types::PyMemoryView>().is_ok() {
        let value = obj.call_method0("tobytes")?.cast_into::<PyBytes>()?;
        rmp::encode::write_bin(out, value.as_bytes()).map_err(to_py)?;
    } else if let Ok(value) = obj.cast::<pyo3::types::PyString>() {
        rmp::encode::write_str(out, value.to_str()?).map_err(to_py)?;
    } else {
        return Err(unsupported_type());
    }

    Ok(())
}

impl LazyTOC {
    fn encode_msgpack<W: Write>(&self, py: Python<'_>, out: &mut W) -> PyResult<()> {
        match self {
            LazyTOC::Leaf { pos } => {
                rmp::encode::write_map_len(out, 1).map_err(to_py)?;
                rmp::encode::write_str(out, "p").map_err(to_py)?;
                rmp::encode::write_array_len(out, 2).map_err(to_py)?;
                rmp::encode::write_uint(out, pos[0]).map_err(to_py)?;
                rmp::encode::write_uint(out, pos[1]).map_err(to_py)?;
            }
            LazyTOC::Blocked { blocks } => {
                rmp::encode::write_map_len(out, 1).map_err(to_py)?;
                rmp::encode::write_str(out, "p").map_err(to_py)?;
                rmp::encode::write_array_len(out, u32::try_from(blocks.len())?).map_err(to_py)?;
                for &(count, start, end) in blocks {
                    rmp::encode::write_array_len(out, 3).map_err(to_py)?;
                    rmp::encode::write_uint(out, count).map_err(to_py)?;
                    rmp::encode::write_uint(out, start).map_err(to_py)?;
                    rmp::encode::write_uint(out, end).map_err(to_py)?;
                }
            }
            LazyTOC::Normal { pos, container } => {
                rmp::encode::write_map_len(out, 2).map_err(to_py)?;
                rmp::encode::write_str(out, "p").map_err(to_py)?;
                rmp::encode::write_array_len(out, 2).map_err(to_py)?;
                rmp::encode::write_uint(out, pos[0]).map_err(to_py)?;
                rmp::encode::write_uint(out, pos[1]).map_err(to_py)?;
                rmp::encode::write_str(out, "t").map_err(to_py)?;
                match container {
                    LazyContainer::Map(items) => {
                        rmp::encode::write_map_len(out, u32::try_from(items.len())?)
                            .map_err(to_py)?;
                        for (key, child) in items {
                            write_primitive(key.bind(py), out)?;
                            child.encode_msgpack(py, out)?;
                        }
                    }
                    LazyContainer::Array(items) => {
                        rmp::encode::write_array_len(out, u32::try_from(items.len())?)
                            .map_err(to_py)?;
                        for child in items {
                            child.encode_msgpack(py, out)?;
                        }
                    }
                }
            }
        }

        Ok(())
    }
}

struct LazyBuffer<W: Write + Seek> {
    buffer: W,
    current_pos: u64, // do not use `stream_position` to reduce syscalls
    initial_pos: u64, // always len(magic) + 20
}

impl<W: Write + Seek> LazyBuffer<W> {
    fn new(buffer: W, initial_pos: u64) -> std::io::Result<Self> {
        Ok(Self {
            buffer,
            current_pos: 0,
            initial_pos,
        })
    }
}

impl<W: Write + Seek> Write for LazyBuffer<W> {
    fn write(&mut self, data: &[u8]) -> std::io::Result<usize> {
        let size = self.buffer.write(data)?;
        self.current_pos += size as u64;
        Ok(size)
    }

    fn flush(&mut self) -> std::io::Result<()> {
        self.buffer.flush()
    }
}

impl<W: Write + Seek> Seek for LazyBuffer<W> {
    fn seek(&mut self, in_pos: std::io::SeekFrom) -> std::io::Result<u64> {
        let pos = self.buffer.seek(in_pos)?;
        self.current_pos = pos;
        Ok(pos)
    }
}

struct LazyWriter<'py> {
    buffer: LazyBuffer<BufWriter<File>>,
    trivial_size: u64,
    small_obj_threshold: u64,
    enable_custom_container: bool,
    has_set: bool,
    has_tuple: bool,
    lazy_reader_t: Bound<'py, PyAny>,
    lazy_list_t: Bound<'py, PyAny>,
    lazy_dict_t: Bound<'py, PyAny>,
}

impl<'py> LazyWriter<'py> {
    fn new(py: Python<'py>, path: &str, magic_len: usize) -> PyResult<Self> {
        let config = py.import("nomad_ext.archive.config")?.getattr("config")?;
        let reader_lib = py.import("nomad_ext.archive.reader")?;

        Ok(Self {
            buffer: LazyBuffer::new(
                BufWriter::with_capacity(
                    config.getattr("write_buffer_size")?.extract()?,
                    File::create(path).map_err(to_py)?,
                ),
                (magic_len + HEADER_TOTAL_LEN) as u64,
            )
            .map_err(to_py)?,
            trivial_size: config.getattr("trivial_size")?.extract()?,
            small_obj_threshold: config
                .getattr("small_obj_optimization_threshold")?
                .extract()?,
            enable_custom_container: config.getattr("enable_custom_container")?.extract()?,
            has_set: config.getattr("has_set")?.extract()?,
            has_tuple: config.getattr("has_tuple")?.extract()?,
            lazy_reader_t: reader_lib.getattr("LazyReader")?,
            lazy_list_t: reader_lib.getattr("LazyList")?,
            lazy_dict_t: reader_lib.getattr("LazyDict")?,
        })
    }

    // this method shall only be called when packing the data
    fn offset(&self) -> PyResult<u64> {
        if self.buffer.current_pos < self.buffer.initial_pos {
            return Err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(
                "Buffer position is before the initial position.",
            ));
        }

        Ok(self.buffer.current_pos - self.buffer.initial_pos)
    }

    fn pack_map(&mut self, value: &Bound<'py, PyDict>) -> PyResult<LazyTOC> {
        let start_pos = self.offset()?;
        let mut all_trivial = true;
        let mut items = Vec::with_capacity(value.len());

        rmp::encode::write_map_len(&mut self.buffer, u32::try_from(value.len())?).map_err(to_py)?;

        for (k, v) in value.iter() {
            write_primitive(&k, &mut self.buffer)?;
            let node = self.pack(&v)?;
            if all_trivial && !node.is_trivial(self.trivial_size) {
                all_trivial = false;
            }
            items.push((k.unbind(), node));
        }

        Ok(build_tree(
            start_pos,
            self.offset()?,
            all_trivial,
            LazyContainer::Map(items),
            self.small_obj_threshold,
        ))
    }

    fn pack_array(
        &mut self,
        iter: impl Iterator<Item = Bound<'py, PyAny>>,
        len: usize,
    ) -> PyResult<LazyTOC> {
        let start_pos = self.offset()?;
        let mut all_trivial = true;
        let mut items = Vec::with_capacity(len);

        rmp::encode::write_array_len(&mut self.buffer, u32::try_from(len)?).map_err(to_py)?;

        for item in iter {
            let node = self.pack(&item)?;
            if all_trivial && !node.is_trivial(self.trivial_size) {
                all_trivial = false;
            }
            items.push(node);
        }

        Ok(build_tree(
            start_pos,
            self.offset()?,
            all_trivial,
            LazyContainer::Array(items),
            self.small_obj_threshold,
        ))
    }

    fn pack_map_deque(
        &mut self,
        mut deque: VecDeque<(Bound<'py, PyAny>, Bound<'py, PyAny>)>,
    ) -> PyResult<LazyTOC> {
        let len = deque.len();
        let start_pos = self.offset()?;
        let mut all_trivial = true;
        let mut items = Vec::with_capacity(len);

        rmp::encode::write_map_len(&mut self.buffer, u32::try_from(len)?).map_err(to_py)?;

        while let Some((k, v)) = deque.pop_front() {
            write_primitive(&k, &mut self.buffer)?;
            let node = self.pack(&v)?;
            if all_trivial && !node.is_trivial(self.trivial_size) {
                all_trivial = false;
            }
            items.push((k.unbind(), node));
        }

        Ok(build_tree(
            start_pos,
            self.offset()?,
            all_trivial,
            LazyContainer::Map(items),
            self.small_obj_threshold,
        ))
    }

    fn pack_array_deque(&mut self, mut deque: VecDeque<Bound<'py, PyAny>>) -> PyResult<LazyTOC> {
        let len = deque.len();
        let start_pos = self.offset()?;
        let mut all_trivial = true;
        let mut items = Vec::with_capacity(len);

        rmp::encode::write_array_len(&mut self.buffer, u32::try_from(len)?).map_err(to_py)?;

        while let Some(item) = deque.pop_front() {
            let node = self.pack(&item)?;
            if all_trivial && !node.is_trivial(self.trivial_size) {
                all_trivial = false;
            }
            items.push(node);
        }

        Ok(build_tree(
            start_pos,
            self.offset()?,
            all_trivial,
            LazyContainer::Array(items),
            self.small_obj_threshold,
        ))
    }

    fn pack(&mut self, obj: &Bound<'py, PyAny>) -> PyResult<LazyTOC> {
        if obj.is_exact_instance_of::<PyDict>() {
            return self.pack_map(obj.cast::<PyDict>()?);
        }
        if obj.is_exact_instance_of::<PyList>() {
            let value = obj.cast::<PyList>()?;
            return self.pack_array(value.iter(), value.len());
        }
        if self.enable_custom_container {
            if obj.is_instance(&self.lazy_reader_t)? {
                return self.pack(&obj.call_method0("unwrap")?);
            }
            // handle custom classes
            // !!! must support standard `.items()` method
            if obj.is_instance_of::<PyDict>() || obj.is_instance(&self.lazy_dict_t)? {
                return self.pack_map_deque(map_to_deque(obj)?);
            }
            // handle custom classes
            // !!! must support iterator protocol
            if obj.is_instance_of::<PyList>() || obj.is_instance(&self.lazy_list_t)? {
                return self.pack_array_deque(obj.try_iter()?.collect::<PyResult<VecDeque<_>>>()?);
            }
        }
        if self.has_tuple
            && let Ok(value) = obj.cast::<PyTuple>()
        {
            return self.pack_array(value.iter(), value.len());
        }
        if self.has_set
            && let Ok(value) = obj.cast::<PySet>()
        {
            let mut items: Vec<Bound<'py, PyAny>> = value.iter().collect();
            items.sort_by(|a, b| a.compare(b).unwrap_or(std::cmp::Ordering::Equal));
            let length = items.len();
            return self.pack_array(items.into_iter(), length);
        }

        let start_pos = self.offset()?;

        write_primitive(obj, &mut self.buffer)?;

        Ok(LazyTOC::Leaf {
            pos: [start_pos, self.offset()?],
        })
    }
}

fn encode_header(value: u64) -> PyResult<[u8; HEADER_FIELD_LEN]> {
    let mut encoded = Vec::new();
    rmp::encode::write_uint(&mut encoded, value).map_err(to_py)?;
    let mut out = [0u8; HEADER_FIELD_LEN];
    let start = HEADER_FIELD_LEN - encoded.len();
    out[start..].copy_from_slice(&encoded);
    Ok(out)
}

/// Serialize `obj` into a msgpack-based archive at the local file `path`.
///
/// The layout is byte-identical to the one produced by the pure Python `LazyWriter`
/// with the default (msgpack) codec.
#[pyfunction]
pub fn dump_msgpack(py: Python<'_>, path: String, obj: Bound<'_, PyAny>) -> PyResult<()> {
    let magic: Vec<u8> = py
        .import("nomad_ext.archive.writer")?
        .getattr("LazyWriter")?
        .getattr("magic")?
        .extract()?;
    let header_pos = std::io::SeekFrom::Start(magic.len() as u64);

    let mut writer = LazyWriter::new(py, &path, magic.len())?;
    writer.buffer.write_all(&magic).map_err(to_py)?;
    writer
        .buffer
        .write_all(&[0u8; HEADER_TOTAL_LEN])
        .map_err(to_py)?;

    let toc = writer.pack(&obj)?;
    let toc_start_pos = writer.offset()?;
    toc.encode_msgpack(py, &mut writer.buffer)?;
    let toc_end_pos = writer.offset()?;

    writer.buffer.seek(header_pos).map_err(to_py)?;
    let toc_start = encode_header(toc_start_pos)?;
    let toc_size = encode_header(toc_end_pos - toc_start_pos)?;
    writer.buffer.write_all(&toc_start).map_err(to_py)?;
    writer.buffer.write_all(&toc_size).map_err(to_py)?;
    writer.buffer.flush().map_err(to_py)?;

    Ok(())
}
