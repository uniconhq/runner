"""`unicon-step` in this process, in a job's workspace laid out in place:
the task, workflow and submission checkouts under `step/in/`, and earlier
steps' artifacts under `step/in/art/`. Each step's variables are its job's
in forge's goldens (fixtures/), with each `${{ }}` filled as Forgejo fills
it from the call's inputs. A test stands in for the primitive by writing
`step/outputs.json` and `step/out/`.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

import unicon_step

FIXTURES = Path(__file__).parent / "fixtures"
RUN = "1704e1d77872"
"""The classic task's one run."""
WHOLE = re.compile(r"\$\{\{ (inputs|needs)\.([A-Za-z0-9_.-]+) \}\}")


def write(path: Path | str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)


def checkout(case: str, into: str) -> None:
    shutil.copytree(FIXTURES / case, Path("step/in", into))


def jobs(case: str, file: str) -> dict[str, Any]:
    path = FIXTURES / case / ".forgejo/workflows" / file
    found: dict[str, Any] = yaml.safe_load(path.read_text())["jobs"]
    return found


def filled(text: str, inputs: Mapping[str, str], needs: Mapping[str, str]) -> str:
    """`text` as Forgejo gives it: a whole input or nested output by its
    value, `null` for an input not passed, and the prefix written in."""
    whole = WHOLE.fullmatch(text)
    if whole is not None and whole[1] == "inputs":
        return inputs.get(whole[2], "null")
    if whole is not None:
        return needs[whole[2]]
    return text.replace("${{ inputs.prefix }}", inputs.get("prefix", ""))


def called(case: str, file: str, job: str, outer: Mapping[str, str]) -> dict[str, str]:
    """What the call `job` passes the workflow it calls."""
    given = jobs(case, file)[job]["with"]
    return {name: filled(value, outer, {}) for name, value in given.items()}


def variables(
    job: str,
    inputs: Mapping[str, str],
    case: str = "classic-workflow",
    file: str = "main.yml",
    needs: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The variables the job `job` of `case`'s `file` gives `prepare`."""
    steps = jobs(case, file)[job]["steps"]
    prep = next(each for each in steps if each.get("id") == "prep")
    return {
        name: filled(value, inputs, needs or {}) for name, value in prep["env"].items()
    }


GRADE = called("classic-task", "grade.yml", "grade", {})
"""The classic task's call of the classic workflow."""


def submitted(inputs: dict[str, Any]) -> None:
    document = {"schema_version": 6, "inputs": inputs}
    write("step/in/submission/submission.json", json.dumps(document))


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A grading job's workspace: the classic task's test, the classic
    workflow's diff script, and a submission of one Python file."""
    monkeypatch.chdir(tmp_path)
    write("step/in/task/1.in", "1 1\n")
    write("step/in/task/1.ans", "2\n")
    write("step/in/workflow/diff/diff.py", "print('diff')\n")
    write("step/in/workflow/diff/program.yaml", "reports: {score: {}}\n")
    write("step/in/submission/files/code/main.py", "print(2)\n")
    submitted(
        {"code": {"files": ["files/code/main.py"]}, "language": {"value": "python"}}
    )
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github-output"))
    return tmp_path


def prepared(
    monkeypatch: pytest.MonkeyPatch,
    job: str,
    inputs: Mapping[str, str] = GRADE,
    *,
    case: str = "classic-workflow",
    file: str = "main.yml",
    runs: list[str] | None = None,
    early: list[str] | None = None,
    needs: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run `prepare` as the job `job` of `case`'s `file` given `inputs`, in
    a step folder holding only `in/`, and what it told the runner and
    wrote."""
    for name in ("inputs.json", "outputs.json", "skipped"):
        Path("step", name).unlink(missing_ok=True)
    shutil.rmtree("step/out", ignore_errors=True)
    shutil.rmtree(unicon_step.MADE, ignore_errors=True)
    Path(os.environ["GITHUB_OUTPUT"]).write_text("")
    for name in list(os.environ):
        if name.startswith(unicon_step.PORT):
            monkeypatch.delenv(name)
    run = {"runs": runs or [RUN], "early": early if early is not None else [RUN]}
    for name, value in variables(job, inputs, case, file, needs).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("RUN", json.dumps(run))
    monkeypatch.setenv("MINUTES", "5")
    monkeypatch.setenv("CHECKOUT_SECONDS", "240")
    unicon_step.prepare()
    found: dict[str, Any] = {
        "output": Path(os.environ["GITHUB_OUTPUT"]).read_text().splitlines(),
        "skipped": Path("step/skipped").exists(),
    }
    for name in ("inputs", "outputs"):
        if Path(f"step/{name}.json").exists():
            found[name] = json.loads(Path(f"step/{name}.json").read_text())
    return found


def ran(step: str, outputs: dict[str, Any], files: dict[str, str]) -> None:
    """Stand in for the primitive, then upload what it wrote as `step`'s
    artifact and download it, as the next job does."""
    write("step/outputs.json", json.dumps({"schema_version": 6} | outputs))
    for path, text in files.items():
        write(Path("step", path), text)
    artifact = Path("step/in/art", f"out-{step}")
    artifact.mkdir(parents=True)
    shutil.copy("step/outputs.json", artifact)
    if files:
        shutil.copytree("step/out", artifact / "out")


def solved(step: str, outcomes: dict[str, str]) -> None:
    """`step` done per run, each run's outcome and its output file."""
    batch = [
        {
            "run": run,
            "outputs": {"outcome": outcome, "output": {"file": f"out/{n}/output"}},
        }
        for n, (run, outcome) in enumerate(outcomes.items(), start=1)
    ]
    files = {f"out/{n}/output": f"{n}\n" for n in range(1, len(outcomes) + 1)}
    ran(step, {"batch": batch}, files)


THREE = ["r1", "r2", "r3"]


def three_runs() -> dict[str, str]:
    """The classic task's call with three runs, each with its test."""
    for n in (1, 2, 3):
        write(f"step/in/task/{n}.in", f"{n} {n}\n")
        write(f"step/in/task/{n}.ans", f"{2 * n}\n")
    return GRADE | {
        "input": json.dumps({"task": [f"/{n}.in" for n in (1, 2, 3)]}),
        "answer": json.dumps({"task": [f"/{n}.ans" for n in (1, 2, 3)]}),
    }


def runs_of(found: dict[str, Any]) -> list[str]:
    return [each["run"] for each in found["inputs"]["batch"]]


# a grading


def test_a_step_done_per_run_names_its_files_where_they_are(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = prepared(monkeypatch, "solution")

    assert found["output"] == ["limit=60"]
    assert found["inputs"] == {
        "schema_version": 6,
        "batch": [
            {
                "run": RUN,
                "inputs": {
                    "language": "python",
                    "memory_limit": 256,
                    "source": {"folder": "in/submission/files/code"},
                    "stdin": {"file": "in/task/1.in"},
                    "time_limit": 2,
                },
            }
        ],
    }
    assert not unicon_step.MADE.exists()


def test_a_later_step_takes_its_typed_values_files_and_manifest(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prepared(monkeypatch, "solution")
    solved("solution", {RUN: "accepted"})

    found = prepared(monkeypatch, "compare")

    (only,) = found["inputs"]["batch"]
    assert only["inputs"] == {
        "files": {
            "files": {
                "answer": {"file": "in/task/1.ans"},
                "output": {"file": "in/art/out-solution/out/1/output"},
            }
        },
        "language": "python",
        "manifest": {"file": "in/made/1/manifest.json"},
        "memory_limit": 256,
        "source": {"folder": "in/workflow/diff"},
        "time_limit": 3,
    }
    manifest = json.loads(Path("step/in/made/1/manifest.json").read_text())
    assert manifest == {"reports": {"score": {}}}


def test_a_manifest_is_read_as_forge_reads_it(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        "step/in/workflow/diff/program.yaml",
        "reports: {no: {}, score: {at_least: 010}}\n",
    )
    prepared(monkeypatch, "solution")
    solved("solution", {RUN: "accepted"})

    prepared(monkeypatch, "compare")

    manifest = json.loads(Path("step/in/made/1/manifest.json").read_text())
    assert manifest == {"reports": {"no": {}, "score": {"at_least": 10}}}


def test_no_named_files_reach_the_primitive_as_none(work: Path) -> None:
    step = unicon_step.Step(
        {
            "RUN": json.dumps({"runs": [RUN], "early": [RUN]}),
            "MINUTES": "5",
            "CHECKOUT_SECONDS": "240",
            "TYPES": json.dumps({"files": "named_files"}),
            "PORT_files": "{}",
        }
    )

    assert step.item(None, None) == {"files": {"files": {}}}


def test_a_manifest_that_does_not_read_fails_the_step_and_is_never_logged(
    work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write("step/in/workflow/diff/program.yaml", "reports: [secret\n")
    prepared(monkeypatch, "solution")
    solved("solution", {RUN: "accepted"})

    found = prepared(monkeypatch, "compare")

    assert "error" in found["outputs"] and found["output"] == ["skip=true"]
    logged = capsys.readouterr()
    assert "secret" not in logged.out + logged.err


@pytest.mark.parametrize(
    ("outcome", "compared"),
    [
        ("accepted", True),
        ("accepted", True),
        ("runtime_error", False),
        ("time_limit", False),
    ],
    ids=["accepted", "wrong_answer", "runtime_error", "time_limit"],
)
def test_the_four_outcomes_reach_compare_only_when_solution_accepted(
    work: Path, monkeypatch: pytest.MonkeyPatch, outcome: str, compared: bool
) -> None:
    """A wrong answer is a run solution accepted and compare judges; a crash
    or a run out of time stops the run at solution."""
    prepared(monkeypatch, "solution")
    solved("solution", {RUN: outcome})

    found = prepared(monkeypatch, "compare")

    assert found["skipped"] is not compared
    assert found["output"] == (["limit=60"] if compared else ["skip=true"])
    assert "outputs" not in found


def test_the_early_runs_go_first_each_with_its_own_files(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = three_runs()

    found = prepared(monkeypatch, "solution", inputs, runs=THREE, early=["r3"])

    assert runs_of(found) == ["r3", "r1", "r2"]
    stdin = [each["inputs"]["stdin"] for each in found["inputs"]["batch"]]
    assert stdin == [{"file": f"in/task/{n}.in"} for n in (3, 1, 2)]
    assert (
        runs_of(prepared(monkeypatch, "solution", inputs, runs=THREE, early=[]))
        == THREE
    )


def test_a_run_an_earlier_step_stopped_is_left_out(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = three_runs()
    solved("solution", {"r1": "accepted", "r3": "runtime_error", "r2": "accepted"})

    found = prepared(monkeypatch, "compare", inputs, runs=THREE, early=["r1", "r3"])

    assert runs_of(found) == ["r1", "r2"]
    later = found["inputs"]["batch"][1]["inputs"]["files"]["files"]
    assert later == {
        "answer": {"file": "in/task/2.ans"},
        "output": {"file": "in/art/out-solution/out/3/output"},
    }


def test_a_compile_error_stops_every_run(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = three_runs()
    log = {"outcome": "compile_error", "log": "main.py:1: SyntaxError"}
    ran("solution", {"batch": [{"run": r, "outputs": log} for r in THREE]}, {})

    found = prepared(monkeypatch, "compare", inputs, runs=THREE)

    assert found["output"] == ["skip=true"] and found["skipped"]
    assert "inputs" not in found and "outputs" not in found


def test_a_step_after_a_left_out_step_is_left_out_too(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write("step/in/art/out-solution/skipped", "")

    found = prepared(monkeypatch, "compare")

    assert found["output"] == ["skip=true"] and found["skipped"]


@pytest.mark.parametrize(
    ("artifact", "error"),
    [
        ({}, "the step solution gave nothing (it crashed, or its machine was lost)"),
        (
            {"outputs.json": '{"schema_version": 6, "error": "boom"}'},
            "the step solution failed, so this step reads nothing",
        ),
    ],
)
def test_a_step_whose_earlier_step_gave_nothing_or_failed_is_its_error(
    work: Path, monkeypatch: pytest.MonkeyPatch, artifact: dict[str, str], error: str
) -> None:
    Path("step/in/art/out-solution").mkdir(parents=True)
    for name, text in artifact.items():
        write(Path("step/in/art/out-solution", name), text)

    found = prepared(monkeypatch, "compare")

    assert found["output"] == ["skip=true"]
    assert found["outputs"] == {"schema_version": 6, "error": error}


def test_a_run_whose_part_the_submission_did_not_give_is_left_out(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = GRADE | {
        "code": json.dumps({"entrant": "code", "part": [1, 2]}),
        "input": json.dumps({"task": ["/1.in", "/1.in"]}),
    }
    write("step/in/submission/files/code/1/main.py", "print(1)\n")
    submitted(
        {
            "code": {"parts": {"1": {"files": ["files/code/1/main.py"]}}},
            "language": {"value": "python"},
        }
    )

    found = prepared(
        monkeypatch, "solution", inputs, runs=["part-1", "part-2"], early=[]
    )

    (only,) = found["inputs"]["batch"]
    assert only["run"] == "part-1"
    assert only["inputs"]["source"] == {"folder": "in/submission/files/code/1"}


def test_a_task_path_leaving_the_task_is_refused_and_never_logged(
    work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    inputs = GRADE | {"input": json.dumps({"task": ["/../submission/submission.json"]})}

    found = prepared(monkeypatch, "solution", inputs)

    assert found["outputs"]["error"] == "a path leaves step/in/task"
    logged = capsys.readouterr()
    assert "submission.json" not in logged.out + logged.err


@pytest.mark.parametrize(
    ("given", "read"),
    [
        ({"time_limit": '"2.5"'}, {"time_limit": 2.5}),
        ({"language": '"python"'}, {"language": "python"}),
        ({"memory_limit": '"1e3"'}, {"memory_limit": 1000.0}),
    ],
)
def test_a_value_passed_as_text_is_read_as_its_ports_type(
    work: Path,
    monkeypatch: pytest.MonkeyPatch,
    given: dict[str, str],
    read: dict[str, Any],
) -> None:
    found = prepared(monkeypatch, "solution", GRADE | given)

    inputs = found["inputs"]["batch"][0]["inputs"]
    assert {name: inputs[name] for name in read} == read


@pytest.mark.parametrize(
    ("given", "error"),
    [
        ({"time_limit": '"two"'}, "the port time_limit is not given a number"),
        ({"time_limit": '"true"'}, "the port time_limit is not given a number"),
        ({"input": '"1.in"'}, "the port stdin is given a value, not a file"),
    ],
)
def test_a_value_not_of_its_ports_type_is_the_steps_error(
    work: Path, monkeypatch: pytest.MonkeyPatch, given: dict[str, str], error: str
) -> None:
    found = prepared(monkeypatch, "solution", GRADE | given)

    assert found["outputs"]["error"] == error


def test_the_environment_file_holds_the_lock_for_this_machine_and_its_pieces_links(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each piece of every language locked for this machine is named by its
    SHA-256 at the job's Forgejo, as a large file of the platform's public
    package store; none of another machine's."""
    here = unicon_step.PLATFORMS[platform.machine().lower()]
    monkeypatch.setenv("GITHUB_SERVER_URL", "http://forge.test:3000")
    conda, wheel, jar, npm, other = (character * 64 for character in "abcde")

    def piece(digest: str) -> dict[str, Any]:
        return {"sha256": digest, "size": 1}

    python = {
        "fingerprint": "f" * 64,
        "conda": [piece(conda)],
        "pypi": [piece(wheel)],
        "maven": [],
        "npm": [],
    }
    java = {"fingerprint": "f" * 64, "conda": [piece(conda)], "pypi": []}
    java |= {"maven": [piece(jar)], "npm": [piece(npm)]}
    lock = {
        "version": 3,
        "prefix": "/env",
        "platforms": {
            here: {"python": python, "java": java},
            "other": {"python": python | {"conda": [piece(other)]}},
        },
    }
    write("step/in/task/lock.json", json.dumps(lock))

    found = prepared(
        monkeypatch, "solution", GRADE | {"environment": '{"task": "/lock.json"}'}
    )

    environment = found["inputs"]["batch"][0]["inputs"]["environment"]
    store = "http://forge.test:3000/unicon/packages.git/info/lfs/objects"
    assert json.loads(Path("step", environment["file"]).read_text()) == {
        "version": 3,
        "prefix": "/env",
        "platform": here,
        "languages": {"python": python, "java": java},
        "pieces": {each: f"{store}/{each}" for each in (conda, wheel, jar, npm)},
    }


# a nested workflow


def test_a_nested_workflow_takes_its_inputs_and_gives_its_output_through_forgejo(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The box workflow, called by a task, calls a workflow as its step
    `box`, here the classic one taking `box`'s `source` as its `code`: the
    step inside reads what `box` passes it, under the prefix `box.`, and
    `count` reads the output Forgejo hands up."""
    outer = {"prefix": "", "code": '{"entrant": "code"}', "name": '"you"'}
    inner = called("box-workflow", "main.yml", "box", outer)
    assert inner["prefix"] == "box."
    assert inner["n"] == '"3"'
    write("step/in/workflow/count/count.py", "print('count')\n")

    given = GRADE | {"prefix": inner["prefix"], "code": inner["source"]}
    solution = prepared(monkeypatch, "solution", given)
    solved("box.solution", {RUN: "accepted"})
    result = '{"step": "box.solution", "output": "output"}'
    count = prepared(
        monkeypatch,
        "count",
        outer,
        case="box-workflow",
        needs={"box.outputs.result": result},
    )

    assert solution["inputs"]["batch"][0]["inputs"]["source"] == {
        "folder": "in/submission/files/code"
    }
    assert count["inputs"]["batch"] == [
        {
            "run": RUN,
            "inputs": {
                "language": "python",
                "source": {"folder": "in/workflow/count"},
                "stdin": {"file": "in/art/out-box.solution/out/1/output"},
            },
        }
    ]


# a private copy


def test_a_private_copy_reads_its_files_from_the_task(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shutil.rmtree("step/in/workflow")
    write("step/in/task/workflows/classic/diff/diff.py", "print('diff')\n")
    write("step/in/task/workflows/classic/diff/program.yaml", "reports: {score: {}}\n")
    solved("solution", {RUN: "accepted"})
    inputs = called("private-copy", "grade.yml", "grade", {})

    found = prepared(
        monkeypatch, "compare", inputs, case="private-copy", file="classic.yml"
    )

    given = found["inputs"]["batch"][0]["inputs"]
    assert given["source"] == {"folder": "in/task/workflows/classic/diff"}
    manifest = json.loads(Path("step", given["manifest"]["file"]).read_text())
    assert manifest == {"reports": {"score": {}}}


# a save


@pytest.fixture
def save(work: Path) -> Path:
    """A save's workspace: the task's check, its workflow pinned as pin 0
    for the builds, and no submission."""
    shutil.rmtree("step/in/submission")
    write("step/in/task/checks/good/main.py", "print(2)\n")
    shutil.copytree("step/in/workflow", "step/in/pins/0")
    return work


def test_a_build_reads_its_pinned_workflow(
    save: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = prepared(
        monkeypatch, "build-compare", {}, case="check-task", file="save.yml"
    )

    assert found["inputs"] == {
        "schema_version": 6,
        "inputs": {"language": "python", "source": {"folder": "in/pins/0/diff"}},
    }


def test_a_check_takes_its_submission_from_the_task(
    save: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = called("check-task", "save.yml", "c1", {})
    assert inputs["prefix"] == "c1-"

    solution = prepared(monkeypatch, "solution", inputs)
    solved("c1-solution", {RUN: "accepted"})
    compare = prepared(monkeypatch, "compare", inputs)

    assert solution["inputs"]["batch"][0]["inputs"] == {
        "language": "python",
        "memory_limit": 256,
        "source": {"folder": "in/task/checks/good"},
        "stdin": {"file": "in/task/1.in"},
        "time_limit": 2,
    }
    files = compare["inputs"]["batch"][0]["inputs"]["files"]["files"]
    assert files["output"] == {"file": "in/art/out-c1-solution/out/1/output"}


# a value program


@pytest.fixture
def scoring(work: Path) -> Path:
    """`score.yml`'s `exec-mean` job: the task with a value program, and no
    workflow or submission."""
    shutil.rmtree("step/in/workflow")
    shutil.rmtree("step/in/submission")
    write("step/in/task/programs/mean/mean.py", "print('mean')\n")
    write(
        "step/in/task/programs/mean/program.yaml",
        "reports: {mean: {better: higher, at_least: 5e-1}}\n",
    )
    return work


def scored(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    return prepared(monkeypatch, "exec-mean", {}, case="value-task", file="score.yml")


def test_a_value_program_reads_its_runs_from_the_fetched_runs_file(
    scoring: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entries = [
        {"id": "other", "verdict": "accepted"},
        {"id": RUN, "verdict": "accepted"},
    ]
    write("step/in/art/out-fetch/runs.json", json.dumps({"runs": entries}))

    found = scored(monkeypatch)

    inputs = found["inputs"]["inputs"]
    assert inputs["source"] == {"folder": "in/task/programs/mean"}
    assert (inputs["time_limit"], inputs["memory_limit"]) == (2, 256)
    runs = inputs["files"]["files"]["runs.json"]["file"]
    assert json.loads(Path("step", runs).read_text()) == {"runs": [entries[1]]}
    assert json.loads(Path("step", inputs["manifest"]["file"]).read_text()) == {
        "reports": {"mean": {"better": "higher", "at_least": 0.5}}
    }


def test_a_value_program_with_no_results_is_its_error(
    scoring: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = scored(monkeypatch)

    assert found["outputs"]["error"] == (
        "no results: the grading's runs file did not arrive"
    )


# seal


@pytest.fixture
def sealed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A step folder after its primitive: plain outputs, and a link inside
    `in/`, which the upload never takes."""
    monkeypatch.chdir(tmp_path)
    write("step/in/task/1.ans", "2\n")
    Path("step/in/task/link").symlink_to("/etc")
    write("step/outputs.json", "{}")
    write("step/out/1/output", "2\n")
    return tmp_path


def test_seal_passes_plain_files_and_folders(sealed: Path) -> None:
    assert unicon_step.main(["unicon-step", "seal"]) == 0


@pytest.mark.parametrize(
    "made",
    [
        lambda: Path("step/out/1/host").symlink_to("/etc/hostname"),
        lambda: Path("step/out/1/folder").symlink_to("/etc"),
        lambda: os.mkfifo("step/out/1/fifo"),
        lambda: os.link("step/in/task/1.ans", "step/out/1/answer"),
        lambda: os.link("step/out/1/output", "step/out/1/twice"),
    ],
    ids=["link", "folder-link", "fifo", "hard-link", "hard-link-inside"],
)
def test_seal_fails_on_a_link_a_fifo_or_a_hard_link(sealed: Path, made: Any) -> None:
    made()

    assert unicon_step.main(["unicon-step", "seal"]) == 1


def test_seal_fails_when_outputs_json_is_a_link(sealed: Path) -> None:
    Path("step/outputs.json").unlink()
    Path("step/outputs.json").symlink_to("/proc/self/environ")

    assert unicon_step.main(["unicon-step", "seal"]) == 1


def test_the_command_is_prepare_or_seal() -> None:
    assert unicon_step.main(["unicon-step"]) == 2
    assert unicon_step.main(["unicon-step", "report"]) == 2
