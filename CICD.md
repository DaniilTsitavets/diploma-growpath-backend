# CI/CD of the GrowPath backend

How the four Python services (commerce, entitlement, plant-care, expert-consultation) and the shared library in this repository are checked, built and handed over for deployment.

Markers: **[fact]** confirmed by the files of this repository as of 2026-12-04; **[verify]** the value lives in GitHub settings and cannot be seen from the files; **[gap]** a requirement of the criterion that is not met yet (section 10).

## 1. Scope and tools

- Tool: **GitHub Actions**. Workflows: `.github/workflows/ci.yml`, `.github/workflows/release-images.yml`; helpers: `.github/actions/ecr-image`, `.github/scripts/select-services.sh`; `.github/dependabot.yml`.
- This repository does the CI part (lint, tests) and builds the delivery artifact: a multi-architecture Docker image per service in Amazon ECR. The deployment itself is not in this repository: after the image is published, the pipeline opens a pull request in the GitOps repository (`diploma-growpath-argocd`), where Argo CD picks the change up.

## 2. Pipeline diagram

```mermaid
flowchart LR
  P1["pull request"] --> L["lint: ruff check + format"]
  L --> T["tests x4 + library, PostgreSQL 16, coverage >= 70%"]
  T --> G["ci gate"]
  M["push to main"] --> C2["CI again"] --> S["select changed services"]
  S --> B["build amd64 + arm64 on native runners"]
  B --> U["one multi-arch tag in ECR"]
  U --> R["PR 'Bump image' in the GitOps repository"]
```

Text version:

```
pull request -> changes filter -> lint -> tests (x4 services + library, PostgreSQL, coverage >= 70%) -> ci gate
push to main -> CI -> select services -> build (service x arch) -> publish one tag to ECR -> PR with the new tag in GitOps
```

## 3. CI (`ci.yml`) [fact]

Triggers: `pull_request` and `workflow_call` (the release workflow calls it after a merge). Parallel runs of the same branch are cancelled on a PR (`concurrency`).

| Job | What it does |
|---|---|
| `changes` | Runs `git diff` against the PR base or the previous commit. If nothing under `libs/`, `services/`, `contracts/`, `pyproject.toml`, `uv.lock` or `ci.yml` changed, the heavy jobs are skipped |
| `lint` | `uv sync --frozen`, `ruff check`, `ruff format --check` |
| `library` | Tests of the shared library `libs/observability` |
| `test` | A matrix of 4 services with a PostgreSQL 16 service container; unit, contract and database tests; **coverage gate 70%** (`--cov-fail-under=70`) |
| `ci` | Final gate with `if: always()`: fails on `failure` or `cancelled`, skipped jobs are fine. It is the single check a branch rule can require: it always reports, so a PR never waits forever for a skipped job |

Tests: about 1,750 test functions (commerce 189, entitlement 177, plant-care 1041, expert-consultation 338, library 7; counted by `def test_`, parametrized cases not expanded). Contract tests (`test_contracts.py`, `test_event_contracts.py`) fail when the OpenAPI or AsyncAPI files in `contracts/` do not match the code.

The same checks run locally: `make lint`, `make test-unit` (no database), `make test` (starts a throwaway PostgreSQL from `compose.test.yml`).

## 4. Image build and publish (`release-images.yml`) [fact]

Triggers: `push` to `main` (paths `services/**`, `libs/**`, `pyproject.toml`, `uv.lock`) and `workflow_dispatch` (one service or `all`). Runs never overlap (`concurrency: build`, no cancellation).

1. `ci`: CI runs again on `main`.
2. `select`: `select-services.sh` decides which services to rebuild: all four when the shared library or the lock file changed, otherwise only the services whose `services/<name>/` changed.
3. `build`: a matrix of **service x architecture** on native runners (`ubuntu-latest` for amd64, `ubuntu-24.04-arm` for arm64, no emulation). Sign-in to AWS by OIDC; the image is pushed **by digest** without a tag. Layer cache: `cache-from/to: type=gha`.
4. `publish`: joins the two digests into one multi-architecture tag with `docker buildx imagetools create` and checks it with `imagetools inspect`. The tag is the first 12 characters of the commit SHA; tags in ECR are immutable. Before building, the `ecr-image` action checks whether the tag exists, so a re-run of the same commit does not build again.
5. The same job takes a token of the GitHub App `growpath-ci`, edits `image.tag` in `apps/prod/<service>*.yaml` of the GitOps repository (`yq`) and opens a PR "Bump <service> image to <tag>" as `growpath-ci[bot]`.

If the build of one service fails, the other services are still published (`fail-fast: false`), and the failed service gets no PR with a new tag, so a broken image is never offered for deployment.

## 5. Docker images [fact]

Each `services/<name>/Dockerfile` is a **multi-stage build**: a `builder` stage on `python:3.12-slim` runs `uv sync --frozen --no-dev` (third-party packages first, so that layer is rebuilt only when a lock file or `pyproject.toml` changes), then a minimal runtime stage copies the virtual environment. `RUN --mount=type=cache` keeps the uv cache. The container runs as a non-root user (UID 10001) and the image only starts `uvicorn` (it never migrates).

## 6. Environments [fact]

| Environment | What it is | How it is created |
|---|---|---|
| Local (dev) | Docker Compose: 4 services, 4 PostgreSQL databases, LocalStack (SNS, SQS, S3, Cognito, API Gateway) | `make up`; stack check `make verify` (`scripts/verify-localstack.sh`), demo `make demo` |
| Test (CI) | A throwaway PostgreSQL 16 (service container in Actions, `compose.test.yml` locally) | Created for the duration of a job |
| Production | Owned by the GitOps and infrastructure repositories; this repository only supplies the image | The tag bump PR |

There is no cloud Dev or Staging: the project has one cloud environment (prod) because the AWS budget is limited; the LocalStack stack plays the role of an intermediate one.

## 7. Artifacts

| Artifact | Created by | Stored in | Version |
|---|---|---|---|
| Docker image of each service (linux/amd64 + linux/arm64, one tag) | `release-images.yml` | Amazon ECR `growpath/<service>` | first 12 chars of the commit SHA, immutable |
| Intermediate image digests | `build` | Actions artifacts (1 day) | inside one run only |
| OpenAPI and AsyncAPI contracts | `make contracts` (committed) | `contracts/` in Git | commit; checked by the contract tests |

## 8. Security [fact]

- No long-lived AWS keys: sign-in by **OIDC** (`aws-actions/configure-aws-credentials`) into a role that can only push to the service ECR repositories and only for jobs of the `prod` environment of this repository.
- Secrets (the GitHub App id and private key, the role ARN) are in GitHub Secrets; none are in code or YAML.
- `permissions: contents: read` by default; `id-token: write` only on the jobs that sign in to AWS.
- The actions in `release-images.yml` and `.github/actions/ecr-image` are pinned by commit SHA; `ci.yml` references tags (`@v7`). Dependabot updates the actions weekly with a 7-day cooldown.
- A GitHub App (limited to one repository) opens the GitOps PR instead of a personal token.
- Images run as non-root.
- There is no static security analysis of dependencies or code yet: [gap].

## 9. Mapping to the criterion

| Requirement | Where it is implemented | How to check |
|---|---|---|
| Pipeline diagram | section 2 | this file |
| Tool description | section 1 | |
| What is automated and why | sections 3-5 | |
| List of artifacts | section 7 | ECR `growpath/<service>` |
| Environments | section 6 | |
| CI: lint and formatting | `ruff check`, `ruff format --check` (job `lint`) | Actions > CI > `lint` |
| CI: build | Docker image build per service and architecture (`release-images.yml`) | Actions > Release images > `build` |
| CI: unit tests | about 1,750 tests, contract and database tests | Actions > CI > `test`, the final pytest line |
| CD (at least one type) | publishing to the ECR registry and an automatic PR into the GitOps repository; the rollout is done there | Release images > `publish` |
| Automatic triggers | `push`, `pull_request`, `workflow_dispatch` | Actions tab |
| Dependency cache | `setup-uv` (cache on by default on hosted runners [verify in the log]); `cache-from type=gha` for Docker layers | `Cache restored` lines |
| Artifacts | images in ECR | ECR console |
| Fails on errors | no `continue-on-error`; the `ci` job fails on `failure` | a PR with a red check |
| Logs and reports | pytest logs: test count and per-file coverage; ruff output | any run |
| Deployment cancelled when the build fails | `needs: [select, build]`; a service whose build failed gets no PR | `publish` job |
| Secrets outside the code | section 8 | Settings > Secrets |
| Static security analysis | **[gap]** | section 10 |
| No manual artifact upload | images are pushed by CI only | |
| Pipeline documentation | this file, `docs/deployment.md`, the `README` section on CI | |

Directions of the maximum covered by this repository: **containers** (multi-stage Dockerfiles, Docker Compose with several services), **quality gates** in part (coverage gate 70%, contract tests; no SonarQube, and required review is [verify]), and automatic image tagging by commit SHA. The other directions (zero-downtime rollout, database migrations in CD, infrastructure as code) are implemented in the GitOps and Terraform repositories.

## 10. Known gaps [gap]

1. **Static security analysis** (required by the minimum): there is no `pip-audit`, Sonar, CodeQL or similar step. Dependabot covers GitHub Actions only, not the Python dependencies.
2. **Test report**: the test count and coverage are only in the job logs; there is no JUnit file or job summary.
3. **Branch protection and the required `ci` check** on `main` [verify] in Settings > Branches.
4. `ci.yml` references action tags (`@v7`) instead of commit SHAs, unlike `release-images.yml`.
5. No notifications about pipeline status (Slack, Teams, Discord).
6. Dependency cache for `setup-uv` should be confirmed in a run log [verify].

## 11. Evidence for the reviewer

| What to show | Where to find it |
|---|---|
| A successful CI with the test count and coverage | Actions > CI > a green run > job `test (plant-care)` |
| A failed run | any earlier red run, or a PR with a deliberate lint error |
| The multi-architecture build | Actions > Release images > job `publish`, the `imagetools inspect` output |
| The bump PR created by the bot | the GitOps repository, pull requests titled `Bump ... image` |
| Pipeline files and history | `.github/` and the commit history of this repository |
