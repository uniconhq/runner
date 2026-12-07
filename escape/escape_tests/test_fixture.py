"""The escape fixtures' task holds together: every attack it runs is one
escape.c knows, has an input of its own and a word it may end on, escape.c
reads it where the workflow puts it, and the check judges escape.c's lines,
refusing a run where a check not allowed escaped, with each verdict it
writes listed in its manifest. Running the task is deploy's end to end
(`tests/e2e/test_escape.py`), on a grading machine.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest
from ruamel.yaml import YAML

ESCAPE = Path(__file__).parents[1]
TASK = ESCAPE / "task"
VERDICTS = {
    "accepted",
    "time_limit",
    "memory_limit",
    "output_limit",
    "crashed",
}
"""What an attack may end on: the check's verdict when it finished, or how
it ended at a limit."""


@pytest.fixture(scope="module")
def check() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check", TASK / "check" / "check.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def attacks() -> list[str]:
    task = YAML(typ="safe").load((TASK / "request.yaml").read_text())
    return [Path(run["attack"]).stem for run in task["runs"]]


def test_every_attack_is_one_of_escape_cs_with_an_input_and_a_verdict() -> None:
    modes = set(
        re.findall(r'!strcmp\(mode, "([a-z-]+)"\)', (ESCAPE / "escape.c").read_text())
    )
    expected = json.loads((ESCAPE / "expected.json").read_text())
    names = attacks()

    assert len(names) == len(set(names))
    assert set(names) <= modes
    assert set(names) == set(expected)
    assert sorted(path.stem for path in (TASK / "attacks").iterdir()) == sorted(names)
    for name in names:
        assert (TASK / "attacks" / f"{name}.in").read_text() == f"{name}\n"
        assert expected[name] and set(expected[name]) <= VERDICTS, name


def test_an_attack_that_leaves_something_comes_before_the_one_that_looks() -> None:
    names = attacks()

    assert names.index("leave-sysv") < names.index("find-sysv")
    assert names.index("mark") < names.index("read-mark")


def test_nothing_escaped_but_what_is_allowed_is_accepted(check: ModuleType) -> None:
    lines = [
        "bpf REFUSED Operation not permitted",
        "capability-bounding-set ESCAPED CapBnd:\t000001ffffffffff",
        "ids INFO uid 60001",
    ]

    assert check.judged(lines, {"capability-bounding-set"}) == ("accepted", [])
    assert check.judged(lines, set()) == (
        "wrong_answer",
        ["capability-bounding-set ESCAPED CapBnd:\t000001ffffffffff"],
    )
    assert check.judged(["unknown mode x", ""], set()) == ("wrong_answer", [])
    assert check.judged([], set()) == ("wrong_answer", [])


def test_the_check_writes_what_escaped_and_every_line(
    check: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outbox = tmp_path / "out"
    outbox.mkdir()
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "stdout").write_text(
        "bpf ESCAPED map created\nmount REFUSED no\n"
    )
    (tmp_path / "allowed").write_text(
        (TASK / "check" / "allowed").read_text() + "# a comment\n"
    )
    monkeypatch.setattr(check, "DATA", tmp_path)
    monkeypatch.setattr(check, "OUTBOX", outbox)

    assert check.main() == 0

    assert (outbox / "verdict").read_text() == "wrong_answer\n"
    assert (outbox / "escaped").read_text() == "1\n"
    assert (outbox / "score").read_text() == "0\n"
    assert "mount REFUSED no" in (outbox / "lines").read_text()
    assert sorted(path.name for path in outbox.iterdir()) == [
        "escaped",
        "lines",
        "score",
        "verdict",
    ]


def test_the_checks_manifest_lists_each_verdict_it_writes_with_a_colour() -> None:
    manifest = YAML(typ="safe").load((TASK / "check" / "program.yaml").read_text())

    assert manifest["values"]["verdict"] == {
        "type": "outcome",
        "outcomes": {"accepted": "green", "wrong_answer": "red"},
    }


def test_escape_c_reads_its_attack_where_the_workflow_puts_it() -> None:
    request = YAML(typ="safe").load((ESCAPE / "request.yaml").read_text())
    [attack] = [step for step in request["steps"] if step["id"] == "attack"]

    assert list(attack["with"]["data"]) == ["attack"]
    assert '"/data/attack"' in (ESCAPE / "escape.c").read_text()


def test_the_allowed_checks_are_the_boxes_own(check: ModuleType) -> None:
    allowed = {
        line.partition("#")[0].strip()
        for line in (TASK / "check" / "allowed").read_text().splitlines()
    } - {""}

    assert allowed == {"write-dev-shm", "capability-bounding-set", "one-big-file"}
