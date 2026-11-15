"""The step helper image on a real Docker: it has the tools the standard
actions and `score.yml`'s fetch need, runs as uid 1000, has git write a
link in a checkout as a plain file, and runs `prepare` and `seal` on a
job's workspace as its own user. Run with `pytest -m docker`.
"""

from __future__ import annotations

import io
import json
import tarfile
import uuid
from pathlib import Path

import pytest

from step_tests.lab import docker, docker_ready, image
from step_tests.test_step import GRADE, RUN, submitted, variables, write

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_ready(), reason="needs a Docker daemon"),
]


def run(script: str, *options: str) -> list[str]:
    found = docker("run", "--rm", *options, image("step-helper"), "sh", "-c", script)
    return found.splitlines()


def test_the_image_has_what_the_actions_and_the_steps_need() -> None:
    node, lfs, curl, usage, code = run(
        "node --version; git lfs version >/dev/null && echo lfs; "
        "curl --version >/dev/null && echo curl; unicon-step 2>&1; echo $?"
    )
    assert node.startswith("v20.")
    assert (lfs, curl) == ("lfs", "curl")
    assert usage == "unicon-step: prepare or seal"
    assert code == "2"


def test_the_image_runs_as_uid_1000_and_git_writes_a_link_as_a_plain_file() -> None:
    found = run(
        "id -u; id -g; git config --system core.symlinks; "
        "cd /tmp && git init -q a && ln -s /etc/hostname a/link "
        "&& git -C a add link && git -C a -c user.name=u -c user.email=u@u "
        "commit -qm link && git clone -q a b "
        "&& if test -L b/link; then echo link; else echo plain $(cat b/link); fi"
    )
    assert found == ["1000", "1000", "false", "plain /etc/hostname"]


def test_prepare_and_seal_run_in_the_image_as_its_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The classic task's `solution` job, its workspace owned by uid 1000
    as the runner leaves it: `prepare` writes its inputs, `seal` passes the
    step's files, then fails on a link the primitive left."""
    monkeypatch.chdir(tmp_path)
    write("step/in/task/1.in", "1 1\n")
    write("step/in/submission/files/code/main.py", "print(2)\n")
    submitted(
        {"code": {"files": ["files/code/main.py"]}, "language": {"value": "python"}}
    )
    name = f"unicon-step-lab-{uuid.uuid4().hex[:8]}"
    script = (
        "cd /w && unicon-step prepare && cat output step/inputs.json && echo "
        "&& unicon-step seal && echo sealed "
        "&& mkdir step/out && ln -s /etc step/out/etc; unicon-step seal; echo $?"
    )
    given = variables("solution", GRADE) | {
        "RUN": json.dumps({"runs": [RUN], "early": [RUN]}),
        "MINUTES": "5",
        "CHECKOUT_SECONDS": "240",
        "GITHUB_OUTPUT": "/w/output",
    }
    docker(
        "create",
        "--name",
        name,
        *(option for each in given.items() for option in ("--env", "=".join(each))),
        image("step-helper"),
        "sh",
        "-c",
        script,
    )
    try:
        docker("cp", "--archive", "-", f"{name}:/", given=owned(tmp_path))
        found = docker("start", "--attach", name).splitlines()
    finally:
        docker("rm", "--force", name, check=False)

    limit, inputs, sealed, link, code = found
    assert limit == "limit=60"
    assert '"source": {"folder": "in/submission/files/code"}' in inputs
    assert (sealed, link, code) == ("sealed", "step/out/etc", "1")


def owned(root: Path) -> bytes:
    """`root`'s `step/` as a tar under `w/`, every entry uid and gid 1000."""

    def mine(entry: tarfile.TarInfo) -> tarfile.TarInfo:
        entry.uid = entry.gid = 1000
        return entry

    folder = mine(tarfile.TarInfo("w"))
    folder.type, folder.mode = tarfile.DIRTYPE, 0o755
    found = io.BytesIO()
    with tarfile.open(fileobj=found, mode="w") as archive:
        archive.addfile(folder)
        archive.add(root / "step", "w/step", filter=mine)
    return found.getvalue()
