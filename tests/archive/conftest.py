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

import random
from dataclasses import fields

import pytest

from nomad_ext.archive.config import config, configure
from nomad_ext.archive.writer import LazyWriter
from tests.archive.generate import generate_random_json


@pytest.fixture(scope='session', autouse=True)
def archive_config():
    configure(disable_gc=True)


@pytest.fixture(autouse=True)
def isolate_global_state():
    """Restore the global archive config and magic bytes after every test."""
    saved_config = {f.name: getattr(config, f.name) for f in fields(config)}
    saved_magic = LazyWriter.magic
    yield
    for name, value in saved_config.items():
        setattr(config, name, value)
    LazyWriter.magic = saved_magic


@pytest.fixture(scope='function')
def json_base():
    return {
        'title': 'example glossary',
        'GlossDiv': {
            'title': 'S',
            'GlossList': {
                'GlossEntry': {
                    'ID': 'SGML',
                    'SortAs': 'SGML',
                    'GlossTerm': 'Standard Generalized Markup Language',
                    'Acronym': 'SGML',
                    'Abbrev': 'ISO 8879:1986',
                    'GlossDef': {
                        'para': 'A meta-markup language, used to create markup languages such as DocBook.',
                        'GlossSeeAlso': ['GML', 'XML'],
                    },
                    'GlossSee': 'markup',
                }
            },
        },
        'empty_list': [],
        'none_list': [None],
    }


@pytest.fixture(scope='function')
def json_before(json_base):
    return {
        'glossary': json_base,
        'some_tuple': (1, 2, 3),
        'some_set': {1, 2, 3},
    }


@pytest.fixture(scope='function')
def json_after(json_base):
    return {
        'glossary': json_base,
        'some_tuple': [1, 2, 3],
        'some_set': [1, 2, 3],
    }


@pytest.fixture(scope='session', autouse=True)
def global_random_seed():
    random.seed(62352)


@pytest.fixture(scope='session')
def random_huge_data() -> dict:
    return {'id': generate_random_json(6, 8)}


@pytest.fixture(scope='session')
def random_medium_data() -> dict:
    return {'id': generate_random_json(5, 10)}
