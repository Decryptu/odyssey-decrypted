"""`requires` strings compile to the access rules they describe.

Needs the packaged world, so it runs in a clean subprocess like the other
live tests: set SMOAP_LIVE_AP=1.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(
    os.environ.get("SMOAP_LIVE_AP") != "1",
    reason="set SMOAP_LIVE_AP=1 to run (needs the vendor/Archipelago checkout)",
)

_CHILD = r'''
import importlib, os, sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, sys.argv[1]); os.chdir(sys.argv[1])
from worlds.AutoWorld import AutoWorldRegister
world_type = AutoWorldRegister.world_types["Odyssey Decrypted"]
rules = importlib.import_module(world_type.__module__ + ".Rules")

class World:
    item_name_to_item = {"A": {"name": "A", "category": ["Cat"]},
                         "B": {"name": "B", "category": ["Cat"]},
                         "This or That": {"name": "This or That"}}
    def get_item_counts(self): return {"A": 5, "B": 1}

class State:
    def __init__(self, **have): self.have = have
    def count(self, name, player): return self.have.get(name, 0)
    def has(self, name, player, n=1): return self.count(name, player) >= n

def check(text, want, **have):
    got = rules._compile_expression(World(), 1, text, "test")(State(**have))
    assert got is want, (text, have, got)

check("|A| and |B|", False, A=1)
check("|A| and |B|", True, A=1, B=1)
check("|A| or |B| and 0", False, A=1)      # Same precedence, from the left.
check("|A| or (|B| and 0)", True, A=1)
check("!|A|", True)
check("|A:half|", False, A=1)
check("|A:half|", True, A=2)
check("|A:50%|", False, A=2)               # Percentages round up.
check("|A:all|", True, A=5)
check("|@Cat:3|", True, A=2, B=1)
check("|@Nothing|", False)
check("|This or That|", True, **{"This or That": 1})
for bad in ("|A| and", "|A| |B|", "(|A|))"):
    try:
        rules._compile_expression(World(), 1, bad, "test")
    except KeyError:
        continue
    raise AssertionError(bad)

from test.general import setup_multiworld
first, second = (setup_multiworld(world_type, seed=1).worlds[1] for _ in range(2))
assert first.item_counts is not second.item_counts
print("OK")
'''


def test_rule_compiler():
    result = subprocess.run(
        [sys.executable, "-c", _CHILD, str(REPO / "vendor" / "Archipelago")],
        capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0 and "OK" in result.stdout, result.stdout + result.stderr
