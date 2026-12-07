"""Check a primitive repository's primitive.yaml against the primitive contract.

    python scripts/check_declaration.py PRIMITIVE_SCHEMA_JSON PRIMITIVE_REPO

primitive-exec's CI and release run this, from the runner release named in
their workflows, and validate it against the schema's declaration. The
declaration names neither the primitive nor its image, which deploy picks.
The file is read as the forge reads it, YAML 1.2's core schema with exact
numbers (core_yaml.py), so an option `no` is the text `no` here as there.
Exits 1 and lists every problem when there is one.

A number output's bounds are compared here too, at_least no more than at_most,
since a JSON schema can't compare two values, and so are a programs port's
outputs. So is what one port says of another: at most one programs port, a
links port only beside one, and a limit from input, sum or max naming a
number input, or with values an enum whose options values names exactly, and
a default_from naming a number input beside it. An outcome said to be once
must be one of the outcomes the port lists. Each form is checked as the
shared keys plus that form's keys, and two forms a step's inputs could both
fit are refused, since the forge picks the one form whose required inputs a
step gives and which declares all it gives.
"""

import json
import math
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

import core_yaml

DECLARATION = "primitive.yaml"


def load_declaration(root: Path) -> dict[str, Any]:
    """Read primitive.yaml as it is in the repository at `root`."""
    document = core_yaml.load((root / DECLARATION).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"{DECLARATION} is not a mapping")
    return document


def problems(schema: dict[str, Any], root: Path) -> list[str]:
    """Everything wrong with the declaration of the repository at `root`, one
    line each.
    """
    try:
        declaration = load_declaration(root)
    except core_yaml.YAMLError as refused:
        problem = getattr(refused, "problem", None) or "it is not valid YAML"
        return [f"(top): does not parse as YAML: {problem}"]
    found = []
    registry: Registry[Any] = Registry().with_resource(
        schema["$id"], Resource.from_contents(schema)
    )
    validator = Draft202012Validator(
        {"$ref": f"{schema['$id']}#/$defs/declaration"}, registry=registry
    )
    for error in validator.iter_errors(declaration):
        where = "/".join(str(part) for part in error.absolute_path) or "(top)"
        found.append(f"{where}: {error.message}")
    return found + _form_problems(declaration)


_SHARED = ("title", "description", "schema_version", "cache")


def _form_problems(declaration: dict[str, Any]) -> list[str]:
    """`crossed_bounds`, `programs_problems`, `default_problems` and
    `once_problems` for each form as the shared keys plus that form's keys,
    and `fitting_both` over the forms.
    """
    forms = declaration.get("forms")
    if not isinstance(forms, dict):
        return []
    found = []
    views: list[tuple[str, dict[str, Any]]] = []
    shared = {key: declaration[key] for key in _SHARED if key in declaration}
    for name, form in forms.items():
        if not isinstance(form, dict):
            continue
        view = {**shared, **form}
        views.append((str(name), form))
        for problem in (
            crossed_bounds(view)
            + programs_problems(view)
            + default_problems(view)
            + once_problems(view)
        ):
            found.append(f"forms/{name}/{problem}")
    found += fitting_both(views)
    return found


def fitting_both(forms: list[tuple[str, dict[str, Any]]]) -> list[str]:
    """Each two forms some step's inputs fit both of: a step fits a form
    when it gives every input the form requires and none it does not
    declare, so two forms clash when each declares every input either
    requires. A form whose inputs are a part of another's, as exec's build
    form's are of its one form's, is told apart by an input the other
    requires.
    """
    declared: dict[str, set[str]] = {}
    required: dict[str, set[str]] = {}
    for name, form in forms:
        inputs = form.get("inputs")
        if not isinstance(inputs, dict):
            inputs = {}
        declared[name] = set(inputs)
        required[name] = {
            key
            for key, port in inputs.items()
            if not (isinstance(port, dict) and port.get("optional") is True)
        }
    names = list(declared)
    found = []
    for at, first in enumerate(names):
        for second in names[at + 1 :]:
            given = required[first] | required[second]
            if given <= declared[first] & declared[second]:
                inputs = ", ".join(sorted(given)) or "no inputs"
                found.append(
                    f"forms/{first}, forms/{second}: a step giving {inputs} fits both"
                )
    return found


def crossed_bounds(declaration: dict[str, Any]) -> list[str]:
    """Each number output, the declaration's own and each programs port's,
    whose bound is not a finite number, or whose at_least is above its
    at_most, so no value fits.
    """
    found = crossed_output_bounds(declaration.get("outputs"), "outputs")
    for name, port in programs_ports(declaration).items():
        found += crossed_output_bounds(port.get("outputs"), f"inputs/{name}/outputs")
    return found


def crossed_output_bounds(outputs: object, where: str) -> list[str]:
    """`crossed_bounds` for one map of outputs, at `where`."""
    if not isinstance(outputs, dict):
        return []
    found = []
    for name, port in outputs.items():
        if not isinstance(port, dict):
            continue
        bounds: dict[str, int | Decimal] = {}
        for key in ("at_least", "at_most"):
            value = port.get(key)
            if not isinstance(value, (int, Decimal)) or isinstance(value, bool):
                continue
            if math.isfinite(value):
                bounds[key] = value
            else:
                found.append(f"{where}/{name}/{key}: {value} is not a finite number")
        if len(bounds) == 2 and bounds["at_least"] > bounds["at_most"]:
            found.append(
                f"{where}/{name}: at_least {bounds['at_least']} "
                f"is above at_most {bounds['at_most']}"
            )
    return found


def programs_ports(declaration: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The declaration's inputs of type programs, by name."""
    inputs = declaration.get("inputs")
    if not isinstance(inputs, dict):
        return {}
    return {
        name: port
        for name, port in inputs.items()
        if isinstance(port, dict) and port.get("type") == "programs"
    }


def programs_problems(declaration: dict[str, Any]) -> list[str]:
    """What a schema can't say of programs ports: there is at most one, named
    `programs`, since a step's programs share its outputs' names and a step
    takes its outputs from that one port; such a port needs `outputs_from:
    programs`; a links port links its programs, so needs one; and a limit
    from `sum` or `max` names a programs port and an input it declares, and
    from `input` an input of the declaration's: a number, or with `values`
    an enum whose options are exactly those `values` names.
    """
    programs = programs_ports(declaration)
    found = []
    if len(programs) > 1:
        found.append(f"inputs: {', '.join(programs)} are each a programs port")
    for name in programs:
        if name != "programs":
            found.append(f"inputs/{name}: a programs port must be named programs")
    if programs and declaration.get("outputs_from") != "programs":
        found.append(
            "outputs_from: a declaration with a programs port needs "
            "outputs_from: programs"
        )
    inputs = declaration.get("inputs")
    links = [
        name
        for name, port in (inputs if isinstance(inputs, dict) else {}).items()
        if isinstance(port, dict) and port.get("type") == "links"
    ]
    if links and not programs:
        found.append(f"inputs/{links[0]}: links with no programs port to link")
    limits_from = declaration.get("limits_from")
    for limit, sources in (
        limits_from if isinstance(limits_from, dict) else {}
    ).items():
        for index, given in enumerate(sources if isinstance(sources, list) else []):
            if not isinstance(given, dict):
                continue
            values = given.get("values")
            kind = "enum" if isinstance(values, dict) else "number"
            for over in ("input", "sum", "max"):
                named = given.get(over)
                if not isinstance(named, str):
                    continue
                where = f"limits_from/{limit}/{index}/{over}"
                if over == "input":
                    port, name, entry = "the declaration", named, inputs
                else:
                    port, _, name = named.partition(".")
                    if port not in programs:
                        found.append(f"{where}: {port} is not a programs port")
                        continue
                    entry = programs[port].get("inputs")
                taken = entry.get(name) if isinstance(entry, dict) else None
                if not isinstance(taken, dict) or taken.get("type") != kind:
                    found.append(f"{where}: {port} has no {kind} input {name}")
                elif isinstance(values, dict) and set(values) != set(
                    taken.get("options", [])
                ):
                    found.append(
                        f"limits_from/{limit}/{index}/values: names other than "
                        f"the options of {name}"
                    )
    return found


def default_problems(declaration: dict[str, Any]) -> list[str]:
    """Each default_from, the declaration's own inputs' and each programs
    port's, that names no number input beside it."""
    inputs = declaration.get("inputs")
    sets = [("inputs", inputs)]
    sets += [
        (f"inputs/{name}/inputs", port.get("inputs"))
        for name, port in programs_ports(declaration).items()
    ]
    found = []
    for where, ports in sets:
        if not isinstance(ports, dict):
            continue
        for name, port in ports.items():
            given = port.get("default_from") if isinstance(port, dict) else None
            if not isinstance(given, dict):
                continue
            named = given.get("input")
            taken = ports.get(named) if isinstance(named, str) else None
            if not isinstance(taken, dict) or taken.get("type") != "number":
                found.append(
                    f"{where}/{name}/default_from/input: no number input "
                    f"{named} beside it"
                )
    return found


def once_problems(declaration: dict[str, Any]) -> list[str]:
    """Each outcome the outcome port says is once that is not among the
    outcomes it lists.
    """
    outputs = declaration.get("outputs")
    port = outputs.get("outcome") if isinstance(outputs, dict) else None
    if not isinstance(port, dict):
        return []
    once, listed = port.get("once"), port.get("outcomes")
    if not isinstance(once, list) or not isinstance(listed, dict):
        return []
    return [
        f"outputs/outcome/once: {outcome} is not among its outcomes"
        for outcome in once
        if isinstance(outcome, str) and outcome not in listed
    ]


def main(argv: list[str]) -> int:
    """Check the repository named on the command line against the schema file."""
    if len(argv) != 3:
        print(
            "usage: check_declaration.py PRIMITIVE_SCHEMA_JSON PRIMITIVE_REPO",
            file=sys.stderr,
        )
        return 2
    schema = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    found = problems(schema, Path(argv[2]))
    for problem in found:
        print(f"{DECLARATION}: {problem}", file=sys.stderr)
    if found:
        return 1
    print(f"{DECLARATION} conforms to the declaration in primitive.schema.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
