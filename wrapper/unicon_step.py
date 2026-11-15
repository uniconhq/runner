#!/usr/local/bin/python3 -I
"""`unicon-step`, the step helper's own command, run as plain `run:` lines of
a grading job in the step helper image (plan 6.4, Decision 22).

A step job checks out of the task, the submission and the workflow only the
files its ports name, into `step/in/task`, `step/in/submission` and
`step/in/workflow` (a build at the save, each workflow it reads into
`step/in/pins/<n>`), and downloads each earlier step it reads as
`step/in/art/out-<step path>`. Then:

- `prepare` reads `RUN`, forge's JSON for the grading, each port's type
  from `TYPES` and its value from `PORT_<port>`, one JSON text: a value as
  text, read as the port's type, or a pointer to a file, an entrant's
  input, an earlier step's output or a value per run. It writes
  `step/inputs.json` naming each file where it is: for a step done per
  run, a batch, the early runs first. A step is done per run when a port
  takes a value per run, or reads a step done per run. It leaves out the
  runs the submission gave no part for and those an earlier step stopped,
  and tells the primitive step its time limit, or to skip when no run is
  left. What keeps it from its work is the step's error in
  `outputs.json`; it never writes a value to the log, which the runner
  reads for commands.
- `seal` fails the job when anything under `step/` but `step/in` is a link,
  a FIFO or a hard link, since the upload follows links.
"""

import functools
import json
import os
import platform
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

SCHEMA_VERSION = 6
STEP = Path("step")
IN = STEP / "in"
ART = IN / "art"
MADE = IN / "made"
"""Where `prepare` writes the files it makes: manifests, the environment
file and a value program's runs file."""
SKIPPED = "skipped"
PORT = "PORT_"
MANIFEST = "manifest"
ENVIRONMENT = "environment"
PLATFORMS = {
    "x86_64": "linux-64",
    "amd64": "linux-64",
    "aarch64": "linux-aarch64",
    "arm64": "linux-aarch64",
}
PIECES = ("conda", "pypi", "maven", "npm")
"""A language's lists of pieces in the lock."""
PACKAGES = "unicon/packages"
"""The platform's public repository whose large files are the pieces."""
SEAL = (
    "find step -path step/in -prune -o -type d -o -type f -links 1"
    " -o -print -exec false {} +"
).split()


class Core(yaml.SafeLoader):
    """YAML 1.2's core schema, as forge reads a manifest
    (`forge/domain/yaml_models.py`): no `yes` or `on`, no `1_000`, and
    `010` is ten."""

    yaml_implicit_resolvers: dict[Any, Any] = {}  # noqa: RUF012

    def construct_core_int(self, node: yaml.ScalarNode) -> int:
        text = str(self.construct_scalar(node))
        if text.startswith(("0o", "0x")):
            return int(text[2:], 8 if text[1] == "o" else 16)
        return int(text)


_DIGITS = list("0123456789")
for _name, _pattern, _first in (
    ("null", r"^(?:~|null|Null|NULL|)$", ["~", "n", "N", ""]),
    ("bool", r"^(?:true|True|TRUE|false|False|FALSE)$", list("tTfF")),
    ("int", r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$", ["-", "+", *_DIGITS]),
    (
        "float",
        r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?"
        r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$",
        ["-", "+", ".", *_DIGITS],
    ),
):
    Core.add_implicit_resolver(  # type: ignore[no-untyped-call]
        f"tag:yaml.org,2002:{_name}", re.compile(_pattern), _first
    )
Core.add_constructor("tag:yaml.org,2002:int", Core.construct_core_int)


class StepError(Exception):
    """What kept the step from its work, a sentence for staff."""


class StoppedError(Exception):
    """A run an earlier step stopped, which the step leaves out."""


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) == 2 else ""
    if command == "prepare":
        prepare()
        return 0
    if command == "seal":
        return seal()
    print("unicon-step: prepare or seal", file=sys.stderr)
    return 2


def prepare() -> None:
    STEP.mkdir(exist_ok=True)
    # Every failure is the step's, said in outputs.json and never in the log.
    try:
        Step(dict(os.environ)).lay_out()
    except Exception as error:
        reason = str(error) if isinstance(error, StepError) else repr(error)
        written(
            STEP / "outputs.json", {"schema_version": SCHEMA_VERSION, "error": reason}
        )
        say("skip=true")
        print(
            "unicon-step: the step could not start; outputs.json says why",
            file=sys.stderr,
        )


def seal() -> int:
    found = subprocess.run(SEAL, check=False).returncode
    if found:
        print(
            "unicon-step: each path above is a link, a FIFO or a hard link",
            file=sys.stderr,
        )
    return found


def say(line: str) -> None:
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as found:
        found.write(f"{line}\n")


def written(path: Path, document: Any) -> None:
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def as_text(value: Any) -> str:
    """A scalar's one spelling as text: a boolean as `true` or `false`, a
    number as its shortest decimal with no exponent."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        text = format(Decimal(str(value)), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text == "-0" else text
    return str(value)


def placed(root: Path, path: str, kind: str) -> dict[str, str]:
    """`path` under `root`, named from `step/` as the primitive reads it: a
    folder for a folder port or a path ending in `/`, else a file."""
    found = root / path.removeprefix("/")
    if ".." in found.parts or not found.is_relative_to(root):
        raise StepError(f"a path leaves {root}")
    if kind == "folder" or path.endswith("/"):
        if not found.is_dir():
            raise StepError(f"a folder is not in {root}")
        return {"folder": str(found.relative_to(STEP))}
    if not found.is_file():
        raise StepError(f"a file is not in {root}")
    return {"file": str(found.relative_to(STEP))}


def typed(text: Any, kind: str, port: str) -> Any:
    """A value forge passes as text, read as the port's type."""
    if kind == "links":
        if not isinstance(text, list) or not all(
            isinstance(each, str) for each in text
        ):
            raise StepError(f"the port {port} is not a list of links")
        return text
    if not isinstance(text, str):
        raise StepError(f"the port {port} is given no value as text")
    if kind == "number":
        try:
            number = json.loads(text)
        except ValueError:
            number = None
        if isinstance(number, bool) or not isinstance(number, int | float):
            raise StepError(f"the port {port} is not given a number")
        return number
    if kind == "boolean":
        if text not in ("true", "false"):
            raise StepError(f"the port {port} is not given true or false")
        return text == "true"
    if kind in ("file", "folder"):
        raise StepError(f"the port {port} is given a value, not a file")
    return text


def kind_of(types: dict[str, Any], path: list[str]) -> str:
    """The type of the port at `path`: a programs port's by each program's
    own input, a named file's `file`."""
    found = types.get(path[0])
    if isinstance(found, dict):
        found = found.get(path[2]) if len(path) > 2 else None
    if found is None:
        raise StepError(f"the primitive has no port {'/'.join(path)}")
    return "file" if found == "named_files" else str(found)


def per_run(value: Any) -> bool:
    """Whether a port's value is a column, one value per run."""
    return isinstance(value, dict) and any(
        isinstance(value.get(key), list) for key in ("task", "value", "part")
    )


class Step:
    """One step job: the grading's `RUN`, and each port's type and value."""

    def __init__(self, env: dict[str, str]) -> None:
        self.run: dict[str, Any] = json.loads(env["RUN"])
        self.minutes = int(env["MINUTES"])
        self.checkout = int(env["CHECKOUT_SECONDS"])
        self.types: dict[str, Any] = json.loads(env["TYPES"])
        self.ports: list[tuple[list[str], Any]] = []
        for name, text in sorted(env.items()):
            if name.startswith(PORT):
                value = json.loads(text)
                if value is not None:
                    self.ports.append((name.removeprefix(PORT).split("/"), value))
        self.outputs: dict[str, Any] = {}
        self.made: dict[tuple[str, str], dict[str, str]] = {}

    @functools.cached_property
    def given(self) -> dict[str, Any]:
        """The entrant's inputs, as the submission's `submission.json` names
        them."""
        path = IN / "submission" / "submission.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        if document.get("schema_version") != SCHEMA_VERSION:
            raise StepError("the submission is not written against version 6")
        found: dict[str, Any] = document["inputs"]
        return found

    def lay_out(self) -> None:
        if self.batched():
            batch = []
            for index, run in self.runs():
                try:
                    batch.append({"run": run, "inputs": self.item(index, run)})
                except StoppedError:
                    continue
            document: dict[str, Any] = {"batch": batch} if batch else {}
        else:
            try:
                document = {"inputs": self.item(None, None)}
            except StoppedError:
                document = {}
        if not document:
            (STEP / SKIPPED).touch()
            say("skip=true")
            return
        written(STEP / "inputs.json", {"schema_version": SCHEMA_VERSION} | document)
        say(f"limit={self.minutes * 60 - self.checkout}")

    def batched(self) -> bool:
        """Whether the step is done per run: a port takes a column, or reads
        a step done per run."""
        for _, value in self.ports:
            if per_run(value):
                return True
            if isinstance(value, dict) and "step" in value:
                document = self.outputs_of(value["step"])
                if document is not None and "batch" in document:
                    return True
        return False

    def runs(self) -> list[tuple[int, str]]:
        """Each run with its place among the runs, in the order the
        primitive does them: the early ones first (#649)."""
        runs: list[str] = self.run["runs"]
        early = set(self.run["early"])
        ordered = [(index, run) for index, run in enumerate(runs) if run in early]
        return ordered + [
            (index, run) for index, run in enumerate(runs) if run not in early
        ]

    def item(self, index: int | None, run: str | None) -> dict[str, Any]:
        """The step's inputs for the run at `index`, none for a step done
        once, each port as the primitive reads it: named files under
        `files`, a programs port's programs under `programs`. `StoppedError`
        when an earlier step stopped the run, or the submission gave no part
        for it."""
        found: dict[str, Any] = {}
        for path, value in self.ports:
            kind = kind_of(self.types, path)
            # An empty mapping is a port given no keys, such as no named files.
            leaf = {} if value == {} else self.leaf(value, kind, path, index, run)
            if path[-1] == MANIFEST and len(path) == (3 if self.programs(path) else 1):
                leaf = self.manifest(leaf)
            elif path == [ENVIRONMENT]:
                leaf = self.environment(leaf)
            held = found
            for key in path[:-1]:
                held = held.setdefault(key, {})
            held[path[-1]] = leaf
        for name, port in found.items():
            if self.types.get(name) == "named_files":
                found[name] = {"files": port}
            elif isinstance(self.types.get(name), dict):
                inner = self.types[name]
                found[name] = {
                    "programs": {
                        program: {
                            key: {"files": each}
                            if inner.get(key) == "named_files"
                            else each
                            for key, each in given.items()
                        }
                        for program, given in port.items()
                    }
                }
        return found

    def programs(self, path: list[str]) -> bool:
        return isinstance(self.types.get(path[0]), dict)

    def leaf(
        self, value: Any, kind: str, path: list[str], index: int | None, run: str | None
    ) -> Any:
        """One port's value as the primitive reads it, for the run at
        `index`."""
        port = "/".join(path)
        if not isinstance(value, dict):
            return typed(value, kind, port)
        if "task" in value:
            return placed(IN / "task", self.at(value["task"], index), kind)
        if "value" in value:
            return typed(self.at(value["value"], index), kind, port)
        if "entrant" in value:
            part = self.at(value["part"], index) if "part" in value else None
            return self.entrant(value["entrant"], part, kind)
        if "step" in value:
            return self.output(value["step"], value["output"], kind, run)
        if "workflow" in value:
            root = (
                IN / "workflow"
                if "pin" not in value
                else IN / "pins" / str(value["pin"])
            )
            return placed(root, value["workflow"], kind)
        if "runs" in value:
            return self.runs_file(value["runs"])
        raise StepError(f"the port {port} is given a pointer to nothing")

    def at(self, value: Any, index: int | None) -> Any:
        """A column's value for the run at `index`, or a value for every
        run."""
        if not isinstance(value, list):
            return value
        if index is None:
            raise StepError("a step done once is given a value per run")
        return value[index]

    def entrant(self, name: str, part: int | None, kind: str) -> Any:
        """What the entrant gives `name`, or its part. `StoppedError` for a
        part the submission did not give."""
        found = self.given.get(name)
        if part is not None and found is not None:
            found = found.get("parts", {}).get(str(part))
            if found is None:
                raise StoppedError
        if found is None:
            raise StepError(f"the submission gives nothing for {name}")
        if "value" in found:
            return as_text(found["value"]) if kind == "text" else found["value"]
        if kind == "file":
            (only,) = found["files"]
            return placed(IN / "submission", only, kind)
        folder = f"files/{name}/" + (f"{part}/" if part is not None else "")
        return placed(IN / "submission", folder, kind)

    def output(self, step: str, name: str, kind: str, run: str | None) -> Any:
        """An earlier step's output for `run`. `StoppedError` when that step
        left the run out, or gave an outcome not accepted or no such output."""
        document = self.outputs_of(step)
        if document is None:
            raise StoppedError
        if "outputs" in document:
            outputs = document["outputs"]
        else:
            items = [item for item in document["batch"] if item["run"] == run]
            if not items:
                raise StoppedError
            outputs = items[0]["outputs"]
        if outputs.get("outcome") != "accepted" or name not in outputs:
            raise StoppedError
        value = outputs[name]
        folder = ART / f"out-{step}"
        if isinstance(value, dict) and "file" in value:
            return placed(folder, value["file"], kind)
        if isinstance(value, dict) and "folder" in value:
            return placed(folder, value["folder"].rstrip("/") + "/", kind)
        return as_text(value) if kind == "text" else value

    def outputs_of(self, step: str) -> Any:
        """The `outputs.json` of the earlier step `step`, none when it left
        every run out. `StepError` when it gave nothing, or failed."""
        if step not in self.outputs:
            folder = ART / f"out-{step}"
            if (folder / SKIPPED).is_file():
                self.outputs[step] = None
            else:
                try:
                    text = (folder / "outputs.json").read_text(encoding="utf-8")
                except FileNotFoundError:
                    raise StepError(
                        f"the step {step} gave nothing (it crashed, or its machine "
                        "was lost)"
                    ) from None
                document = json.loads(text)
                if "error" in document:
                    raise StepError(
                        f"the step {step} failed, so this step reads nothing"
                    )
                self.outputs[step] = document
        return self.outputs[step]

    def manifest(self, value: dict[str, str]) -> dict[str, str]:
        """The reports a program declares, its `program.yaml` as the JSON
        exec reads."""
        text = (STEP / value["file"]).read_text(encoding="utf-8")
        return self.make("manifest.json", yaml.load(text, Loader=Core))

    def environment(self, value: dict[str, str]) -> dict[str, str]:
        """The environment file exec reads: the lock's languages for this
        machine's platform, and each of their pieces' link, which exec
        fetches when its cache lacks the piece."""
        locked = json.loads((STEP / value["file"]).read_text(encoding="utf-8"))
        found = PLATFORMS.get(platform.machine().lower())
        languages = locked["platforms"].get(found)
        if languages is None:
            raise StepError(f"the environment locks nothing for this machine, {found}")
        store = f"{os.environ['GITHUB_SERVER_URL']}/{PACKAGES}.git/info/lfs/objects"
        document = {
            "version": locked["version"],
            "prefix": locked["prefix"],
            "platform": found,
            "languages": languages,
            "pieces": {
                piece["sha256"]: f"{store}/{piece['sha256']}"
                for entry in languages.values()
                for source in PIECES
                for piece in entry[source]
            },
        }
        return self.make("environment.json", document)

    def runs_file(self, ids: list[str]) -> dict[str, str]:
        """The runs file a value's program reads: the entries of `ids`, in
        that order, from the runs file of the grading the run scores, which
        `score.yml`'s fetch uploaded as `out-fetch`."""
        try:
            text = (ART / "out-fetch" / "runs.json").read_text(encoding="utf-8")
        except FileNotFoundError:
            raise StepError(
                "no results: the grading's runs file did not arrive"
            ) from None
        entries = {entry["id"]: entry for entry in json.loads(text)["runs"]}
        missing = [run for run in ids if run not in entries]
        if missing:
            raise StepError(f"the grading's runs file has no run {missing[0]}")
        return self.make("runs.json", {"runs": [entries[run] for run in ids]})

    def make(self, name: str, document: Any) -> dict[str, str]:
        """The file `name` holding `document`, written under `in/made/` once
        however many runs read it."""
        key = (name, json.dumps(document, ensure_ascii=False))
        if key not in self.made:
            path = MADE / str(len(self.made) + 1) / name
            path.parent.mkdir(parents=True)
            path.write_text(key[1], encoding="utf-8")
            self.made[key] = {"file": str(path.relative_to(STEP))}
        return self.made[key]


if __name__ == "__main__":
    sys.exit(main(sys.argv))
