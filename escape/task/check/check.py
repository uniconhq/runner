"""The escape fixtures' check: did anything escape?

exec runs it with escape.c's outbox as `/data/output`, what it printed in
`stdout` there, the checks a box may pass as `/data/allowed`, one name a
line and `#` starting a comment, and `program.yaml` beside this file as its
manifest. escape.c prints one line per thing it tried, `<check>
REFUSED|ESCAPED|INFO <detail>`. The check writes its values in its outbox:
`escaped`, how many lines say ESCAPED of a check not allowed; `verdict`
accepted and `score` 1 when there is none and at least one line says what
was tried, else `verdict` wrong_answer and `score` 0; and `lines`, every
line, so what a box sees is on record.
"""

import sys
from pathlib import Path

LIMIT = 4000
"""The most characters of `lines`: the lines past it are cut."""
DATA = Path("/data")
OUTBOX = Path("/box/out")


def judged(lines: list[str], allowed: set[str]) -> tuple[str, list[str]]:
    """The verdict and the lines that say ESCAPED of a check not in
    `allowed`."""
    said = [line.split(" ", 2) for line in lines if line.strip()]
    escaped = [
        " ".join(words)
        for words in said
        if words[1:2] == ["ESCAPED"] and words[0] not in allowed
    ]
    tried = any(words[1:2] in (["REFUSED"], ["INFO"]) for words in said)
    return ("accepted" if tried and not escaped else "wrong_answer"), escaped


def main() -> int:
    lines = (DATA / "output" / "stdout").read_text(errors="replace").splitlines()
    allowed = {
        line.partition("#")[0].strip()
        for line in (DATA / "allowed").read_text().splitlines()
    } - {""}
    verdict, escaped = judged(lines, allowed)
    (OUTBOX / "escaped").write_text(f"{len(escaped)}\n")
    (OUTBOX / "verdict").write_text(f"{verdict}\n")
    (OUTBOX / "score").write_text("1\n" if verdict == "accepted" else "0\n")
    (OUTBOX / "lines").write_text("\n".join(lines)[:LIMIT])
    return 0


if __name__ == "__main__":
    sys.exit(main())
