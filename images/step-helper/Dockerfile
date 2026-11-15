# The step helper image, ghcr.io/uniconhq/step-helper: every job of a grading
# run on Forgejo runs in it, the image its runner's label names. git and
# git-lfs for actions/checkout, node for the standard actions, curl for
# score.yml's fetch, and Python for `unicon-step`, which prepares each step
# for its primitive and seals what the primitive wrote. A primitive runs in
# its own image, as a step of the job. Built from the repo root:
# docker build -f images/step-helper/Dockerfile .

# python:3.14-slim (Debian 13), pulled 2026-09-13. The same digest is in the
# worker Dockerfile; change both together.
FROM python:3.14-slim@sha256:cad9a2c871761c413caa6fdd6441c783451e740a48aaeba60ae62a8b53525ef6

LABEL org.opencontainers.image.title="step-helper" \
      org.opencontainers.image.description="The Unicon step helper: checkout, artifacts and unicon-step for a grading job on Forgejo." \
      org.opencontainers.image.source="https://github.com/uniconhq/runner" \
      org.opencontainers.image.licenses="MIT"

# Debian 13's nodejs is node 20, which the standard actions run on.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates curl git git-lfs nodejs \
    && rm -rf /var/lib/apt/lists/*

# git writes a link in a checkout as a small plain file holding its text, so
# no link reaches a step's files.
RUN git config --system core.symlinks false

COPY images/step-helper/requirements.txt /tmp/requirements.txt
RUN python3 -m pip install --no-cache-dir --no-compile --only-binary=:all: --require-hashes \
        --requirement /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY --chmod=0755 wrapper/unicon_step.py /usr/local/bin/unicon-step

USER 1000:1000
