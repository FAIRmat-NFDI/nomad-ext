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

"""Random JSON-like data generators for archive tests."""

from __future__ import annotations

from random import choice, choices, randint, random
from string import ascii_letters, digits


def generate_token():
    return ''.join(choices(ascii_letters + digits, k=randint(5, 10)))


def generate_deterministic_json(depth=10, width=4):
    if depth == 0:
        return randint(-(2**30), 2**30) * randint(2**10, 2**14)

    seed = random()

    if seed < 0.5:
        return {
            generate_token(): generate_deterministic_json(depth - 1, width)
            for _ in range(width)
        }

    return [generate_deterministic_json(depth - 1, width) for _ in range(width)]


def generate_random_json(depth=10, width=4, simple=False):
    seed = random()

    if depth == 0 or (simple and seed < 0.1):
        return choice(
            [
                randint(-(2**30), 2**30),
                random(),
                choice([True, False]),
                generate_token(),
            ]
        )

    if seed < 0.7:
        return {
            generate_token(): generate_random_json(depth - 1, width, True)
            for _ in range(width)
        }

    if seed < 0.95 or not simple:
        return [generate_random_json(depth - 1, width, True) for _ in range(width)]

    return [randint(2**10, 2**30)] * randint(2**10, 2**14)
