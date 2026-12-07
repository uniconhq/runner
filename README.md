# runner

The contract files that describe gradings, and the check of
`primitive-exec`'s declaration.

It holds:

- `schemas/`: JSON schemas for the result, primitive and submission files.
  `examples/` has a valid example for each.
- `images/worker`: the image that will set up grading machines; today it
  is a placeholder.
- `escape/`: a C program that tries every way out of the sandbox, and a task
  that grades it.
- `scripts/check_declaration.py`: the check `primitive-exec`'s CI and
  release run on its `primitive.yaml`.

`primitive-exec` is the one primitive, an image of its own, which every
grading job runs in. Its command, named in its `primitive.yaml`, takes the
step folder as its one argument and lays out the step from the job's
environment. The forge reads the schemas. `deploy` pins a runner release
and its image digests.

## Run it locally

You need Python 3.14 and [uv](https://docs.astral.sh/uv/).

```
uv sync --locked
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
uv run python scripts/check_contract_files.py
```

To build the worker image by hand:

```
docker build -f images/worker/Dockerfile -t unicon-worker:dev .
```

CI (`.github/workflows/ci.yaml`) runs all of the above, plus zizmor and
actionlint on the workflows.

## Release

1. Set `version` in `pyproject.toml` and merge to `main`.
2. Push a tag `v<version>`, for example `v1.2.3`, on a `main` commit.

`release.yaml` checks that the tag is on `main` and matches `pyproject.toml`.
It reruns all checks. Then it pushes `ghcr.io/uniconhq/worker:v1.2.3`. It
makes a GitHub release with the three schemas and `images.json`, which
names the image by digest.

The first push of a new image makes its package private. Grading machines
pull without logging in, so set the package to public once on the org's
Packages page. Also give the `runner` repo Actions access there. Until then,
pulls fail with a 403.

## Don't break

- The result, primitive and submission schemas share one
  `schema_version` (now 6). Raise it when a shape changes. Readers refuse
  other versions.
- `check_contract_files.py` fails when an example does not validate, or a
  schema field has no example. Update `examples/` with the schemas.
- Never publish an image as `:latest`. Images are pinned by digest.
