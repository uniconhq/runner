"""check_declaration.py against a primitive repository laid out as
primitive-exec is: primitive.yaml at the root, naming no image.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import check_declaration

REPO_ROOT = Path(__file__).parents[2]

DECLARATION = """\
schema_version: 6
command: [/usr/local/bin/exec]
source_builds: {time_ms: 60000, memory_mb: 256, c_memory_mb: 1216}
limits:
  {time_ms: 60000, memory_mb: 1024, pids: 128, output_mb: 64, gpus: 0}
inputs:
  program: {type: folder, runs: true}
  entry: {type: text, optional: true}
  language: {type: enum, options: [python, c, cpp, java]}
outputs:
  binary: {type: file}
  compile_log: {type: text}
  outcome: {type: outcome, outcomes: {finished: green}}
"""


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    document: dict[str, Any] = json.loads(
        (REPO_ROOT / "schemas" / "primitive.schema.json").read_text(encoding="utf-8")
    )
    return document


FORM_KEYS = ("outputs_from", "limits", "limits_from", "inputs", "outputs")


def formed(text: str) -> str:
    """A declaration written as one form's keys at the top, with each of
    those keys moved under `forms/one`; one with forms as it is."""
    if "\nforms:\n" in f"\n{text}":
        return text
    top: list[str] = []
    form: list[str] = []
    into = top
    for line in text.splitlines(keepends=True):
        if line.strip() and not line[0].isspace():
            into = form if line.split(":")[0] in FORM_KEYS else top
        into.append(f"    {line}" if into is form and line.strip() else line)
    return "".join(top) + "forms:\n  one:\n" + "".join(form)


def _repo(tmp_path: Path, declaration: str) -> Path:
    (tmp_path / "primitive.yaml").write_text(formed(declaration), encoding="utf-8")
    return tmp_path


def test_a_declaration_conforms(schema: dict[str, Any], tmp_path: Path) -> None:
    assert check_declaration.problems(schema, _repo(tmp_path, DECLARATION)) == []


def test_an_option_yaml_1_1_would_read_as_false_is_the_text_no(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    """Read as the forge reads it, YAML 1.2, `no` and `on` stay text, so the
    options are text as the contract asks.
    """
    text = DECLARATION.replace("[python, c, cpp, java]", "[yes, no, on, NO]")
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == []
    form = check_declaration.load_declaration(tmp_path)["forms"]["one"]
    assert form["inputs"]["language"]["options"] == ["yes", "no", "on", "NO"]


def test_a_key_given_twice_is_a_problem(schema: dict[str, Any], tmp_path: Path) -> None:
    text = DECLARATION + "command: [x]\n"
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [
        "(top): does not parse as YAML: the key 'command' is given twice"
    ]


def test_an_image_line_is_refused(schema: dict[str, Any], tmp_path: Path) -> None:
    """Deploy picks the image, never the declaration."""
    text = DECLARATION + "image: ghcr.io/x/y@sha256:" + "1" * 64 + "\n"
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert len(found) == 1
    assert "'image' was unexpected" in found[0]


def test_a_declaration_without_a_command_is_refused(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = DECLARATION.replace("command: [/usr/local/bin/exec]\n", "")
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert len(found) == 1
    assert "command" in found[0]


@pytest.mark.parametrize("line", ["name: unicon/compile\n", "version: v2\n"])
def test_the_declaration_names_neither_the_primitive_nor_its_version(
    schema: dict[str, Any], tmp_path: Path, line: str
) -> None:
    """The repo at the forge is the name and its tag the version."""
    found = check_declaration.problems(schema, _repo(tmp_path, line + DECLARATION))
    assert len(found) == 1
    assert line.split(":")[0] in found[0]


def test_a_primitive_and_its_ports_may_say_what_they_are_for(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    """A title and descriptions are for the workflow editor; each is one line."""
    text = (
        "title: Compile\n"
        "description: Compiles the contestant's source into a program.\n"
        + DECLARATION.replace(
            "{type: folder, runs: true}",
            "{type: folder, runs: true, description: The source files.}",
        )
        .replace("{type: file}", "{type: file, description: The program built.}")
        .replace(
            "{type: outcome, outcomes:",
            "{type: outcome, description: Whether it compiled., outcomes:",
        )
    )
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == []


@pytest.mark.parametrize(
    "line",
    [
        'title: ""\n',
        "title: '   '\n",
        'description: "Two\\nlines."\n',
        "description: 3\n",
    ],
)
def test_a_title_or_description_that_is_not_one_line_of_text_is_refused(
    schema: dict[str, Any], tmp_path: Path, line: str
) -> None:
    found = check_declaration.problems(schema, _repo(tmp_path, line + DECLARATION))
    assert len(found) == 1
    assert line.split(":")[0] in found[0]


def test_an_outcome_lists_each_word_it_may_give_with_its_colour(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = DECLARATION.replace(
        "outcome: {type: outcome, outcomes: {finished: green}}",
        "outcome:\n"
        "    type: outcome\n"
        "    outcomes: {finished: green, compile_error: purple}\n"
        "  verdict: {type: outcome, outcomes: {accepted: green, wrong_answer: red}}\n",
    )
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == []


@pytest.mark.parametrize(
    "outcomes",
    [
        "{Finished: green}",
        "{time-limit: amber}",
        "{finished: ''}",
        "{finished: pink}",
        "{finished: the source compiles}",
        "{}",
    ],
)
def test_outcomes_are_words_each_with_a_colour_of_the_set(
    schema: dict[str, Any], tmp_path: Path, outcomes: str
) -> None:
    text = DECLARATION.replace(
        "outcome: {type: outcome, outcomes: {finished: green}}",
        f"outcome: {{type: outcome, outcomes: {outcomes}}}",
    )
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert len(found) == 1
    assert "outcome" in found[0]


@pytest.mark.parametrize(
    ("old", "new", "where"),
    [
        (
            "compile_log: {type: text}",
            "compile_log: {type: text, outcomes: {finished: green}}",
            "compile_log",
        ),
        (
            "compile_log: {type: text}",
            "compile_log: {type: outcome}",
            "compile_log",
        ),
        ("{type: outcome, outcomes: {finished: green}}", "{type: outcome}", "outcome"),
    ],
)
def test_outcomes_are_listed_exactly_on_an_outcome(
    schema: dict[str, Any], tmp_path: Path, old: str, new: str, where: str
) -> None:
    text = DECLARATION.replace(old, new)
    assert text != DECLARATION
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert len(found) == 1
    assert where in found[0]


ONCE = DECLARATION.replace("gpus: 0}", "gpus: 0, once_time_ms: 40000}").replace(
    "compile_log: {type: text}\n"
    "  outcome: {type: outcome, outcomes: {finished: green}}",
    "compile_log: {type: text, once: true}\n"
    "  outcome:\n"
    "    type: outcome\n"
    "    once: [compile_error]\n"
    "    outcomes: {finished: green, compile_error: purple}\n",
)


def test_a_batch_step_may_say_what_it_gives_once_for_every_item(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    """A log and an outcome that are the same for every item, and the time
    to make them, added once to the step's.
    """
    assert ONCE != DECLARATION
    assert check_declaration.problems(schema, _repo(tmp_path, ONCE)) == []


@pytest.mark.parametrize(
    ("old", "new", "where"),
    [
        ("once: [compile_error]", "once: [skipped]", "outcome"),
        ("once: [compile_error]", "once: []", "outcome"),
        ("once: [compile_error]", "once: [compile_error, compile_error]", "outcome"),
        ("once: [compile_error]", "once: true", "outcome"),
        ("{type: text, once: true}", "{type: text, once: [log]}", "compile_log"),
        ("once_time_ms: 40000", "once_time_ms: 0", "limits"),
        ("once_time_ms: 40000", "once_time_ms: 1.5", "limits"),
    ],
)
def test_a_once_key_that_breaks_a_rule_is_refused(
    schema: dict[str, Any], tmp_path: Path, old: str, new: str, where: str
) -> None:
    text = ONCE.replace(old, new)
    assert text != ONCE
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert found
    assert all(where in problem for problem in found)


def test_a_once_outcome_the_port_does_not_list_is_named(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = ONCE.replace("once: [compile_error]", "once: [compile_error, crashed]")
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [
        "forms/one/outputs/outcome/once: crashed is not among its outcomes"
    ]


def test_a_once_outcome_is_checked_in_each_form(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = FORMS.replace(
        "      program: {type: file, runs: true}\n"
        "      manifest: {type: file, runs: false}\n"
        "      time_limit: {type: number}\n"
        "    outputs:\n"
        "      outcome: {type: outcome, outcomes: {finished: green}}",
        "      program: {type: file, runs: true}\n"
        "      manifest: {type: file, runs: false}\n"
        "      time_limit: {type: number}\n"
        "    outputs:\n"
        "      outcome:\n"
        "        type: outcome\n"
        "        once: [compile_error]\n"
        "        outcomes: {finished: green}",
    )
    assert text != FORMS
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [
        "forms/one/outputs/outcome/once: compile_error is not among its outcomes"
    ]


def test_a_file_input_without_its_runs_mark_is_refused(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = DECLARATION.replace("{type: folder, runs: true}", "{type: folder}")
    assert check_declaration.problems(schema, _repo(tmp_path, text)) != []


@pytest.mark.parametrize(
    "line", ["entrypoint: [/usr/local/bin/compile]\n", "network: false\n"]
)
def test_a_field_the_contract_does_not_know_is_refused(
    schema: dict[str, Any], tmp_path: Path, line: str
) -> None:
    found = check_declaration.problems(schema, _repo(tmp_path, DECLARATION + line))
    assert len(found) == 1
    assert line.split(":")[0] in found[0]


DECLARATION_V6 = """\
schema_version: 6
command: [/usr/local/bin/exec]
source_builds: {time_ms: 60000, memory_mb: 256, c_memory_mb: 1216}
cache: true
limits:
  {time_ms: 5000, memory_mb: 256, pids: 128, output_mb: 64, gpus: 0}
limits_from:
  time_ms: [{input: cpu, scale: 2000}, {input: wall, add: 3000}]
  memory_mb: [{input: language, values: {c: 256, kotlin: 1536}, add: 64}]
outputs_from: manifest
inputs:
  program: {type: folder, many: true, runs: true}
  language: {type: enum, options: [c, kotlin]}
  files: {type: named_files, runs: false, optional: true}
  manifest: {type: file, runs: false}
  cpu: {type: number, optional: true, default: 2}
  wall: {type: number, optional: true, default_from: {input: cpu, scale: 2, add: 1}}
outputs:
  time_ms: {type: number, better: lower, at_least: 0}
  score: {type: number, better: higher, at_least: 0, at_most: 1}
  outcome: {type: outcome, outcomes: {finished: green}}
"""


def test_a_version_6_declaration_with_each_new_key_conforms(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    assert check_declaration.problems(schema, _repo(tmp_path, DECLARATION_V6)) == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("better: lower", "better: faster"),
        ("at_least: 0, at_most: 1", "at_least: 2, at_most: 1"),
        ("schema_version: 6", "schema_version: 5"),
        ("schema_version: 6\n", ""),
        ("cache: true", "cache: sometimes"),
        ("  cpu: {type: number,", "  cpu: {type: number, many: true,"),
        ("many: true", "many: yes please"),
        ("optional: true, default: 2", "default: 2"),
        ("  wall: {type: number,", "  wall: {type: text, default: 2,"),
        ("optional: true, default_from:", "default_from:"),
        ("optional: true, default_from:", "optional: true, default: 3, default_from:"),
        ("scale: 2, add: 1}", "scale: 0, add: 1}"),
        ("scale: 2, add: 1}", "add: 1}"),
        ("[{input: cpu, scale: 2000}, {input: wall, add: 3000}]", "[]"),
        ("values: {c: 256, kotlin: 1536}", "values: {}"),
        ("values: {c: 256, kotlin: 1536}", "values: {c: -1, kotlin: 1536}"),
        ("{input: wall, add: 3000}", "{input: wall, max: programs.wall}"),
        (
            "[{input: cpu, scale: 2000}, {input: wall, add: 3000}]",
            "{input: cpu, scale: 2000}",
        ),
    ],
)
def test_a_version_6_declaration_that_breaks_a_rule_is_refused(
    schema: dict[str, Any], tmp_path: Path, old: str, new: str
) -> None:
    text = DECLARATION_V6.replace(old, new)
    assert text != DECLARATION_V6
    assert check_declaration.problems(schema, _repo(tmp_path, text)) != []


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        (
            "{input: wall, add: 3000}",
            "{input: walls, add: 3000}",
            "forms/one/limits_from/time_ms/1/input: the declaration has no number "
            "input walls",
        ),
        (
            "{input: language, values:",
            "{input: cpu, values:",
            "forms/one/limits_from/memory_mb/0/input: the declaration has no enum "
            "input cpu",
        ),
        (
            "{c: 256, kotlin: 1536}",
            "{c: 256, java: 1536}",
            "forms/one/limits_from/memory_mb/0/values: names other than the options "
            "of language",
        ),
    ],
)
def test_a_limit_names_an_input_of_its_kind(
    schema: dict[str, Any], tmp_path: Path, old: str, new: str, problem: str
) -> None:
    """A limit follows a number input, or an enum whose every option
    `values` gives a number."""
    text = DECLARATION_V6.replace(old, new)
    assert text != DECLARATION_V6
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [problem]


def test_a_default_from_names_a_number_input_beside_it(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = DECLARATION_V6.replace(
        "{input: cpu, scale: 2, add: 1}", "{input: files, scale: 2, add: 1}"
    )
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [
        "forms/one/inputs/wall/default_from/input: no number input files beside it"
    ]


def test_bounds_that_cross_are_named(schema: dict[str, Any], tmp_path: Path) -> None:
    text = DECLARATION_V6.replace(
        "at_least: 0, at_most: 1", "at_least: 2.5, at_most: 1"
    )
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [
        "forms/one/outputs/score: at_least 2.5 is above at_most 1"
    ]


@pytest.mark.parametrize("bound", [".inf", "-.inf", ".nan"])
def test_a_bound_that_is_not_finite_is_named(
    schema: dict[str, Any], tmp_path: Path, bound: str
) -> None:
    text = DECLARATION_V6.replace("at_most: 1", f"at_most: {bound}")
    [found] = check_declaration.problems(schema, _repo(tmp_path, text))
    assert found.startswith("forms/one/outputs/score/at_most: ")
    assert found.endswith(" is not a finite number")


def test_equal_bounds_conform(schema: dict[str, Any], tmp_path: Path) -> None:
    text = DECLARATION_V6.replace("at_least: 0, at_most: 1", "at_least: 1, at_most: 1")
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == []


DECLARATION_PROGRAMS = """\
schema_version: 6
command: [/usr/local/bin/exec]
source_builds: {time_ms: 60000, memory_mb: 256, c_memory_mb: 1216}
limits:
  {time_ms: 4000, memory_mb: 512, pids: 1056, output_mb: 64, gpus: 0}
limits_from:
  time_ms: [{max: programs.time_limit, scale: 4000, add: 6000}]
  memory_mb:
    - {sum: programs.memory_limit, add: 512}
    - {max: programs.language, values: {c: 256, kotlin: 1536}, add: 64}
outputs_from: programs
inputs:
  programs:
    type: programs
    inputs:
      program: {type: folder, runs: true}
      language: {type: enum, options: [c, kotlin]}
      files: {type: named_files, runs: false, optional: true}
      time_limit: {type: number}
      memory_limit: {type: number}
      manifest: {type: file, runs: false, optional: true}
      stops_others: {type: boolean, optional: true}
    outputs:
      time_ms: {type: number, better: lower, at_least: 0, at_most: 100}
      ended: {type: outcome, outcomes: {finished: green, time_limit: amber}}
      stopped_by: {type: text, optional: true}
  links: {type: links, optional: true}
outputs:
  facts: {type: file}
  outcome: {type: outcome, outcomes: {finished: green}}
"""


def test_a_declaration_with_programs_conforms(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    found = check_declaration.problems(schema, _repo(tmp_path, DECLARATION_PROGRAMS))
    assert found == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("schema_version: 6", "schema_version: 5"),
        ("    type: programs\n", "    type: programs\n    runs: true\n"),
        ("    outputs:\n      time_ms", "    output:\n      time_ms"),
        ("max: programs.time_limit", "input: programs.time_limit"),
        ("max: programs.time_limit,", "max: programs.time_limit, input: x,"),
        ("max: programs.time_limit", "max: time_limit"),
        ("      program: {type: folder, runs: true}", "      inner: {type: links}"),
        (
            "  links: {type: links, optional: true}",
            "  links: {type: links, runs: true}",
        ),
        ("  facts: {type: file}", "  facts: {type: file, inputs: {}}"),
        ("      manifest: {type: file, runs: false, optional: true}\n", ""),
        ("      program: {type: folder, runs: true}\n", ""),
        (
            "      program: {type: folder, runs: true}",
            "      program: {type: folder, runs: false}",
        ),
        (
            "      program: {type: folder, runs: true}",
            "      program: {type: file, runs: true}",
        ),
    ],
)
def test_a_declaration_with_programs_that_breaks_a_rule_is_refused(
    schema: dict[str, Any], tmp_path: Path, old: str, new: str
) -> None:
    text = DECLARATION_PROGRAMS.replace(old, new)
    assert text != DECLARATION_PROGRAMS
    assert check_declaration.problems(schema, _repo(tmp_path, text)) != []


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        (
            "sum: programs.memory_limit",
            "sum: links.memory_limit",
            "forms/one/limits_from/memory_mb/0/sum: links is not a programs port",
        ),
        (
            "max: programs.time_limit",
            "max: programs.files",
            "forms/one/limits_from/time_ms/0/max: programs has no number input files",
        ),
        (
            "max: programs.time_limit",
            "max: programs.wall",
            "forms/one/limits_from/time_ms/0/max: programs has no number input wall",
        ),
        (
            "max: programs.time_limit",
            "max: programs.language",
            "forms/one/limits_from/time_ms/0/max: programs has no number input "
            "language",
        ),
        (
            "max: programs.language",
            "max: programs.memory_limit",
            "forms/one/limits_from/memory_mb/1/max: programs has no enum input "
            "memory_limit",
        ),
        (
            "{c: 256, kotlin: 1536}",
            "{c: 256}",
            "forms/one/limits_from/memory_mb/1/values: names other than the options "
            "of language",
        ),
        (
            "{c: 256, kotlin: 1536}",
            "{c: 256, kotlin: 1536, rust: 512}",
            "forms/one/limits_from/memory_mb/1/values: names other than the options "
            "of language",
        ),
        (
            "at_least: 0, at_most: 100",
            "at_least: 200, at_most: 100",
            "forms/one/inputs/programs/outputs/time_ms: at_least 200 is above "
            "at_most 100",
        ),
    ],
)
def test_what_a_programs_port_says_of_another_is_checked(
    schema: dict[str, Any], tmp_path: Path, old: str, new: str, problem: str
) -> None:
    text = DECLARATION_PROGRAMS.replace(old, new)
    assert text != DECLARATION_PROGRAMS
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [problem]


def test_two_programs_ports_are_named(schema: dict[str, Any], tmp_path: Path) -> None:
    text = DECLARATION_PROGRAMS.replace(
        "  links: {type: links, optional: true}",
        "  links: {type: links, optional: true}\n  more: {type: programs, "
        "inputs: {program: {type: folder, runs: true}}, outputs: {}}",
    )
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert "forms/one/inputs: programs, more are each a programs port" in found


def test_a_programs_port_must_be_named_programs(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = DECLARATION_PROGRAMS.replace("  programs:\n", "  players:\n").replace(
        "outputs_from: programs\n", ""
    )
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert "forms/one/inputs/players: a programs port must be named programs" in found


def test_a_programs_port_needs_outputs_from_programs(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = DECLARATION_PROGRAMS.replace("outputs_from: programs\n", "")
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [
        "forms/one/outputs_from: a declaration with a programs port needs "
        "outputs_from: programs"
    ]


def test_links_without_a_programs_port_are_named(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = DECLARATION_V6.replace(
        "  manifest: {type: file, runs: false}\n",
        "  manifest: {type: file, runs: false}\n  links: {type: links}\n",
    )
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == [
        "forms/one/inputs/links: links with no programs port to link"
    ]


def test_the_command_line_names_the_schema_and_the_repo(
    schema: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schema_file = tmp_path / "primitive.schema.json"
    schema_file.write_text(json.dumps(schema), encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    _repo(repo, DECLARATION)
    assert check_declaration.main(["", str(schema_file), str(repo)]) == 0
    (repo / "primitive.yaml").write_text(
        formed(DECLARATION) + "cache: maybe\n", encoding="utf-8"
    )
    assert check_declaration.main(["", str(schema_file), str(repo)]) == 1
    assert "primitive.yaml: cache:" in capsys.readouterr().err
    assert check_declaration.main(["", str(schema_file)]) == 2


FORMS = """\
schema_version: 6
command: [/usr/local/bin/exec]
source_builds: {time_ms: 60000, memory_mb: 256, c_memory_mb: 1216}
forms:
  one:
    description: Runs one program.
    outputs_from: manifest
    limits: {time_ms: 1, memory_mb: 1, pids: 1, output_mb: 1, gpus: 0}
    limits_from:
      time_ms: [{input: time_limit, scale: 2000, add: 3000}]
    inputs:
      program: {type: file, runs: true}
      manifest: {type: file, runs: false}
      time_limit: {type: number}
    outputs:
      outcome: {type: outcome, outcomes: {finished: green}}
  programs:
    description: Runs several programs.
    outputs_from: programs
    limits: {time_ms: 1, memory_mb: 1, pids: 1, output_mb: 1, gpus: 0}
    limits_from:
      time_ms: [{max: programs.time_limit, scale: 4000, add: 6000}]
    inputs:
      programs:
        type: programs
        inputs:
          program: {type: folder, runs: true}
          time_limit: {type: number}
          manifest: {type: file, runs: false}
        outputs:
          time_ms: {type: number, better: lower, at_least: 0}
    outputs:
      outcome: {type: outcome, outcomes: {finished: green}}
"""


def test_a_declaration_without_forms_is_refused(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = (
        "schema_version: 6\n"
        "command: [/usr/local/bin/exec]\n"
        "source_builds: {time_ms: 60000, memory_mb: 256, c_memory_mb: 1216}\n"
    )
    (tmp_path / "primitive.yaml").write_text(text, encoding="utf-8")
    found = check_declaration.problems(schema, tmp_path)
    assert found == ["(top): 'forms' is a required property"]


def test_a_two_form_declaration_conforms(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    assert check_declaration.problems(schema, _repo(tmp_path, FORMS)) == []


def test_a_form_key_at_the_top_beside_forms_is_refused(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    text = FORMS + "limits: {time_ms: 1}\n"
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert any("limits" in problem for problem in found)


def test_two_forms_a_step_could_fit_both_of_are_refused(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    """A step giving `shared` gives every input each form requires and none
    either lacks, so the forge could not pick one."""
    text = """\
schema_version: 6
command: [/usr/local/bin/exec]
source_builds: {time_ms: 60000, memory_mb: 256, c_memory_mb: 1216}
forms:
  one:
    limits: {time_ms: 1, memory_mb: 1, pids: 1, output_mb: 1, gpus: 0}
    inputs:
      shared: {type: text}
      extra: {type: text, optional: true}
    outputs:
      outcome: {type: outcome, outcomes: {finished: green}}
  other:
    limits: {time_ms: 1, memory_mb: 1, pids: 1, output_mb: 1, gpus: 0}
    inputs:
      shared: {type: text, optional: true}
      extra: {type: text, optional: true}
    outputs:
      outcome: {type: outcome, outcomes: {finished: green}}
"""
    found = check_declaration.problems(schema, _repo(tmp_path, text))
    assert found == ["forms/one, forms/other: a step giving shared fits both"]


def test_a_form_whose_inputs_are_a_part_of_anothers_is_told_apart(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    """A build form takes only the program, which the one form takes too;
    a step giving the one form's time limit fits only it, and one giving
    the program alone fits only the build form."""
    text = FORMS + (
        "  build:\n"
        "    limits: {time_ms: 1, memory_mb: 1, pids: 1, output_mb: 1, "
        "gpus: 0}\n"
        "    inputs:\n"
        "      program: {type: file, runs: true}\n"
        "    outputs:\n"
        "      outcome: {type: outcome, outcomes: {finished: green}}\n"
    )
    assert check_declaration.problems(schema, _repo(tmp_path, text)) == []
