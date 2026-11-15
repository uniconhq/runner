# runner

The step helper every Unicon grading job runs in, and the contract files that
describe gradings.

It holds:

- `wrapper/unicon_step.py`: `unicon-step`. In a grading job on Forgejo,
  `prepare` writes the primitive's `inputs.json`, naming the checked-out
  and downloaded files where they are, and `seal` refuses a link, FIFO or
  hard link in what the primitive wrote before the upload.
- `schemas/`: JSON schemas for the result, primitive and submission files.
  `examples/` has a valid example for each.
- `images/`: two images. `step-helper` is Python, git, git-lfs, node, curl
  and `unicon-step`, run as uid 1000 with git writing links as plain files;
  every grading job runs in it. `worker` will set up grading machines; today
  it is a placeholder.
- `escape/`: a C program that tries every way out of the sandbox, and a task
  that grades it.
- `.github/workflows/primitive-*.yaml`: the CI and release workflows that
  every `primitive-<name>` repo calls.

A primitive such as `primitive-exec` is an image of its own with `timeout`
in it. Its command, named in its `primitive.yaml`, takes the step folder as
its one argument. The forge writes and reads the schemas. `deploy` pins a
runner release and its image digests.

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

The Docker tests need a running Docker daemon. They build `step-helper` and
run `unicon-step` in it.

```
uv run pytest -m docker
```

To build the images by hand:

```
docker build -f images/worker/Dockerfile -t unicon-worker:dev .
docker build -f images/step-helper/Dockerfile -t unicon-step-helper:dev .
```

CI (`.github/workflows/ci.yaml`) runs all of the above, plus zizmor and
actionlint on the workflows.

## Release

1. Set `version` in `pyproject.toml` and merge to `main`.
2. Push a tag `v<version>`, for example `v1.2.3`, on a `main` commit.

`release.yaml` checks that the tag is on `main` and matches `pyproject.toml`.
It reruns all checks, including the Docker tests. Then it pushes
`ghcr.io/uniconhq/worker:v1.2.3` and `ghcr.io/uniconhq/step-helper:v1.2.3`.
It makes a GitHub release with the three schemas and `images.json`, which
names each image by digest.

The first push of a new image makes its package private. Grading machines
pull without logging in, so set each package to public once on the org's
Packages page. Also give the `runner` repo Actions access there. Until then,
pulls fail with a 403.

A primitive repo calls the shared workflows at a runner tag and passes the
same tag as `runner-ref`:

```yaml
jobs:
  ci:
    uses: uniconhq/runner/.github/workflows/primitive-ci.yaml@v0.13.0
    with:
      runner-ref: v0.13.0
```

A change to those workflows reaches a primitive only when it moves to the new
tag.

## Don't break

- The result, primitive and submission schemas share one
  `schema_version` (now 6). Raise it when a shape changes. Readers refuse
  other versions.
- `check_contract_files.py` fails when an example does not validate, or a
  schema field has no example. Update `examples/` with the schemas.
- Never publish an image as `:latest`. Images are pinned by digest.
- Both Dockerfiles use the same `python:3.14-slim` digest. Change them
  together; CI checks this.
