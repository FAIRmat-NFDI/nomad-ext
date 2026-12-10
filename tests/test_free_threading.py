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

"""On free-threaded CPython, importing nomad_ext must not turn the GIL back on."""

import sys
import sysconfig

import pytest

import nomad_ext._core
import nomad_ext.archive  # noqa: F401  (imports the runtime dependencies too)


@pytest.mark.skipif(
    not sysconfig.get_config_var('Py_GIL_DISABLED'),
    reason='needs a free-threaded build of CPython',
)
def test_gil_stays_disabled():
    # CPython re-enables the GIL, with a RuntimeWarning, when it imports an extension
    # module that does not declare free-threading support.
    assert sys.version_info >= (3, 13)
    assert not sys._is_gil_enabled(), nomad_ext._core.__file__
