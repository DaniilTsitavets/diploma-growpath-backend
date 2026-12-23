# Containerization of the GrowPath backend

How the four services in this repository are packaged and run in containers: images, containers, configuration, resources and measurements. The frontend has its own description in `CONTAINERIZATION.md` of the frontend repository; this document covers the backend only.

Markers: **[fact]** confirmed by the files of this repository, or measured (section 10); **[kubernetes]** implemented in the GitOps repository (`diploma-growpath-argocd`) or the infrastructure repository (`diploma-growpath-terraform`), not in the compose files; **[gap]** a requirement of the criterion that is not met (section 12).

## 1. Scope

- Four services (commerce, entitlement, plant-care, expert-consultation), each with its own Dockerfile and its own PostgreSQL container, plus moto as a stand-in for AWS (SNS, SQS, S3, Cognito), Envoy as the API gateway, a one-shot provisioning container and a one-shot knowledge-base import job. No account or token is needed. A second compose file runs the same services on LocalStack with AWS API Gateway (section 8).
- Third-party components use official images: `postgres:16.15-alpine`, `motoserver/moto:5.2.7`, `envoyproxy/envoy:v1.39.6`, `amazon/aws-cli:2.43.7` (and `localstack/localstack:2026.10.6` in the LocalStack variant).
- The same service images run in production on EKS (built by CI, stored in Amazon ECR); compose is the local deployment.

## 2. Quick start

```bash
cp .env.example .env            # make up does this too
make up                         # builds, starts and waits until every container is healthy
make verify                     # smoke checks of the stack
make down                       # stops it; the database volumes are kept
make reset                      # stops it and deletes the database volumes
make up-debug                   # the services run under debugpy (section 9)
```

`docker compose up -d --build --wait` does the same as `make up` without the seeds. All settings come from the environment (`.env`); there are no hard-coded values in the images.

## 3. Container architecture

```mermaid
flowchart LR
  host["host, 127.0.0.1"] -->|8001| commerce
  host -->|8002| entitlement
  host -->|8003| plant-care
  host -->|8004| expert["expert-consultation"]
  host -->|8080| gateway["gateway (Envoy)"]
  host -->|4566| moto
  gateway --> commerce & entitlement & plant-care & expert
  provision["provision (one-shot)"] --> moto
  subgraph backend["network backend (internet access)"]
    commerce
    entitlement
    plant-care
    expert
    gateway
    moto
    provision
    kb["kb-import (one-shot)"]
  end
  plant-care -->|HTTP| entitlement
  commerce --- c_db[("commerce-db")]
  entitlement --- e_db[("entitlement-db")]
  plant-care --- p_db[("plant-care-db")]
  kb --- p_db
  expert --- x_db[("expert-db")]
```

Text version:

```
host 127.0.0.1:8001-8004 -> commerce, entitlement, plant-care, expert-consultation (container port 8000)
host 127.0.0.1:8080      -> gateway -> the four services (/v1), moto (frontend bucket)
host 127.0.0.1:4566      -> moto
network backend (internet): the four services, gateway, moto, provision, kb-import
network <service>-db-net (internal, no route out): one service + its database
  commerce      - commerce-db      (volume commerce-db-data)
  entitlement   - entitlement-db   (volume entitlement-db-data)
  plant-care    - plant-care-db    (volume plant-care-db-data), kb-import
  expert-consult. - expert-db      (volume expert-db-data)
plant-care -> entitlement over HTTP (quota reservations); every service -> moto (SNS, SQS, S3, Cognito)
```

A service reaches only its own database: the database sits on a private `internal` network shared with that service alone. The database networks have no route to the internet.

Build and delivery pipeline of the same images:

```mermaid
flowchart LR
  src["Dockerfile + uv.lock"] --> ci["GitHub Actions: buildx, amd64 + arm64"]
  ci --> ecr["Amazon ECR, tag = 12 chars of the commit SHA"]
  ecr --> pr["PR with the new tag in the GitOps repository"]
  pr --> argo["Argo CD"] --> eks["EKS pods"]
```

## 4. Images [fact]

All four services have the same Dockerfile apart from the service name (`services/<service>/Dockerfile`, build context is the repository root, because the `uv` workspace lock and the shared library live there).

| Image | Purpose | Final base | Size |
|---|---|---|---|
| `growpath/commerce` | catalog, orders, publishes `order.placed` | `python:3.12-slim` | 272 MB |
| `growpath/entitlement` | tier and quota reservations | `python:3.12-slim` | 272 MB |
| `growpath/plant-care` | journals, AI diagnosis, care chat, escalation (also runs the `kb-import` job) | `python:3.12-slim` | 275 MB |
| `growpath/expert-consultation` | expert tickets and answers | `python:3.12-slim` | 273 MB |
| `growpath/<service>:<tag>-debug` (target `debug`) | the same service with `debugpy`; local debugging only | `python:3.12-slim` | 304 MB (commerce) |
| `postgres:16.15-alpine` | database of each service (official image) | Alpine | 288 MB |
| `motoserver/moto:5.2.7` | AWS stand-in (official image) | | |
| `envoyproxy/envoy:v1.39.6` | API gateway (official image) | | |
| `amazon/aws-cli:2.43.7` | runs the one-shot provisioning (official image) | | |
| `localstack/localstack:2026.10.6` | AWS stand-in of the LocalStack variant | | 1.17 GB |

Base image: `python:3.12-slim` is the official Debian slim image: no compiler in the final image because every dependency is installed as a ready wheel by `uv`. The dependency installer `uv` is copied from a pinned image (`ghcr.io/astral-sh/uv:0.13.7`) and exists only in the build stage.

Stages of a Dockerfile:

1. `builder`: installs the third-party packages (`uv sync --frozen --no-dev --no-editable`), then the service code, into `/srv/.venv`.
2. `debug-venv`: `builder` plus `debugpy`. Only the debug image uses it.
3. `base`: the runtime base shared by the two images: environment, a non-root user, working directory.
4. `debug`: `base` + the virtual environment with `debugpy`; started by `compose.debug.yml`; CI never builds it.
5. `runtime` (the **last** stage, so a build without `--target` gives the production image): `base` + the virtual environment + the service code, user `app`.

Optimizations:

- Multi-stage: compilers, `uv` and the build cache are not in the final image.
- Layer order, unchanging first: the third-party packages are a separate layer that is rebuilt only when `uv.lock` or a `pyproject.toml` changes (the files are bind-mounted into that step, not copied); the code comes last.
- `RUN --mount=type=cache` keeps the `uv` package cache between builds, so nothing is left in the image.
- `UV_COMPILE_BYTECODE=1` compiles bytecode at build time, so the read-only container does not need to write it.
- `.dockerignore` excludes tests, docs, `.git`, virtual environments, caches, scripts, media, compose files and `*.md`; each `COPY` names only what it needs (`pyproject.toml`, `uv.lock`, `libs/observability`, `services/<service>`).
- Base images are pinned (`python:3.12-slim`, `uv:0.13.7`, `postgres:16.15-alpine`, `moto:5.2.7`, `envoy:v1.39.6`, `aws-cli:2.43.7`, `localstack:2026.10.6`); local images carry the explicit tag `${IMAGE_TAG:-dev}`; in CI the tag is the commit SHA. `latest` is not used.
- Cache strategy in CI: BuildKit layer cache in GitHub Actions (`cache-from/to: type=gha`, one scope per service and architecture) on native amd64 and arm64 runners.
- Size: 420-424 MB before the layered build, 272-275 MB after (section 10).

No secret is in an image: the database URL and passwords arrive at run time as environment variables.

## 5. Containers [fact]

| Container | Role | Ports (host to container) | Volumes | Healthcheck | Limits (memory, CPU) | Restart |
|---|---|---|---|---|---|---|
| `commerce` | catalog and orders | `127.0.0.1:8001` to 8000 | none (`/tmp` is a tmpfs) | `GET /health/live`, 5 s | 256 MB, 1.0 | unless-stopped |
| `entitlement` | tier and quotas | `127.0.0.1:8002` to 8000 | none | the same | 256 MB, 1.0 | unless-stopped |
| `plant-care` | journals, AI, chat | `127.0.0.1:8003` to 8000 | none | the same | 512 MB, 1.0 | unless-stopped |
| `expert-consultation` | expert tickets | `127.0.0.1:8004` to 8000 | none | the same | 256 MB, 1.0 | unless-stopped |
| `commerce-db`, `entitlement-db`, `plant-care-db`, `expert-db` | PostgreSQL of one service each | not published (5432 inside) | `<service>-db-data` to `/var/lib/postgresql/data` | `pg_isready`, 5 s | 256 MB, 0.5 | unless-stopped |
| `gateway` | Envoy: routes `/v1`, verifies the Cognito token, sets the identity headers and the correlation id, limits the rate (429), serves the built frontend | `127.0.0.1:8080` | its config, read-only | the port accepts a connection, 5 s | 256 MB, 1.0 | unless-stopped |
| `moto` | AWS stand-in: SNS, SQS, S3, Cognito | `127.0.0.1:4566` | none (state in memory) | `GET /moto-api/`, 3 s | 512 MB, 1.0 | unless-stopped |
| `provision` | one-shot: users, queues with dead-letter queues, topics, buckets | none | `provisioned` (writes the user pool id) | none (exits) | none | no |
| `kb-import` | one-shot import of the knowledge base (profile `import`, `make import-kb`) | none | none | none (exits) | 512 MB, 1.0 | no |

Start order (`depends_on` with `condition: service_healthy`): databases and moto first, then `provision`, the services, and `gateway` last; `plant-care` also waits for `entitlement`; `kb-import` waits for `plant-care`. Each service runs its migrations (`alembic upgrade head`, commerce also `python -m app.seed`) in the container command before `exec uvicorn`, so uvicorn is the main process and receives the stop signal.

Hardening of the application containers (services and `kb-import`): non-root user `app` (UID 10001), read-only root filesystem with a `tmpfs` on `/tmp`, all capabilities dropped, `no-new-privileges`. Checked in a running stack: a write to `/srv` fails with "Read-only file system" while `/tmp` is writable.

Production-readiness inside the containers:

- Logs: JSON on stdout (`timestamp`, `level`, `service`, `logger`, `message`, `correlation_id` and event fields), from `libs/observability`; no log files.
- Graceful shutdown: `exec uvicorn` makes it PID 1 of the container, so SIGTERM triggers uvicorn's graceful stop and the application lifespan hooks.
- One process per container; the queue consumers and the republisher run inside the service process by design.

## 6. Environment variables [fact]

`.env` is git-ignored; `.env.example` lists every variable with throwaway local values. A variable marked required makes `docker compose` stop with a message if it is missing.

| Variable | Used by | Default | Meaning |
|---|---|---|---|
| `LOCALSTACK_AUTH_TOKEN` | localstack (LocalStack variant only) | required there | token of the LocalStack account (secret, never committed) |
| `AWS_DEFAULT_REGION` | provision, services | `us-east-1` | region of the local stack |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | services | `test` | dummy keys that moto and LocalStack accept; the code uses the default credential chain, so on EKS it uses Pod Identity |
| `ROOT_ADMIN_PASSWORD` | provision | empty | password of the local root admin; empty means no admin user |
| `COMMERCE_DB_PASSWORD`, `ENTITLEMENT_DB_PASSWORD`, `PLANT_CARE_DB_PASSWORD`, `EXPERT_DB_PASSWORD` | database and its service | required | throwaway local passwords; applied when the volume is first created (use `make reset` after a change) |
| `IMAGE_TAG` | services | `dev` | tag of the locally built images |
| `PLANT_CARE_MODEL_PROVIDER` | plant-care | `mock` | `mock`, `openrouter` or `bedrock` |
| `PLANT_CARE_MODEL_MOCK_BEHAVIOR` | plant-care | `complete` | scripted outcome of the mock model |
| `PLANT_CARE_OPENROUTER_API_KEY` | plant-care | empty | secret; needed only for `openrouter` |
| `PLANT_CARE_OPENROUTER_MODEL`, `PLANT_CARE_OPENROUTER_CHAT_MODEL` | plant-care | empty | model names for `openrouter` |
| `PLANT_CARE_DIAGNOSIS_SAMPLES`, `..._SAMPLE_TEMPERATURE`, `..._DOMINANT_SUPPORT`, `..._RIVAL_SUPPORTS` | plant-care | `1`, `0.7`, `high`, `medium,high` | tuning of one diagnosis attempt |
| `PLANT_CARE_MODEL_TIMEOUT_SECONDS`, `PLANT_CARE_CHAT_MODEL_TIMEOUT_SECONDS` | plant-care | `30`, `8` | timeout of one model call |
| `PLANT_CARE_LOG_LEVEL` | kb-import | `INFO` | log level of the import |

Fixed in the compose file per service (not meant to be changed locally): `<PREFIX>DATABASE_URL`, the queue URLs and topic ARNs of the service, `<PREFIX>AWS_ENDPOINT_URL` (moto), `PLANT_CARE_ENTITLEMENT_URL`, `PLANT_CARE_*_SECONDS` timings, `EXPERT_CONSULTATION_TICKET_TTL_SECONDS`, `EXPERT_CONSULTATION_COGNITO_USER_POOL_ID`. The prefix is `COMMERCE_`, `ENTITLEMENT_`, `PLANT_CARE_` or `EXPERT_CONSULTATION_`. Variables of the production deployment are listed in `docs/deployment.md`.

Variables set in the image: `PATH`, `UVICORN_HOST=0.0.0.0`, `UVICORN_PORT=8000`, `UVICORN_FACTORY=1`. Build-time only: `UV_COMPILE_BYTECODE`, `UV_LINK_MODE`, `UV_PYTHON_DOWNLOADS`.

## 7. Resources [fact for measured values, estimate otherwise]

Measured on the default stack after a full demo run (2026-12-13, `docker stats`): the four services use 90-110 MiB each, each database 31-53 MiB, moto 86 MiB, the gateway 31 MiB; the whole stack about 0.7 GiB. Limits in compose are ceilings: services 256 MB (plant-care 512 MB), databases 256 MB, moto 512 MB, gateway 256 MB, which sum to about 3 GiB; `kb-import` adds up to 512 MB while it runs. The LocalStack variant needs more: LocalStack used about 520 MiB at rest and is limited to 2 GB.

Minimum for the host (estimate from those numbers): Docker with **2 CPUs and 4 GiB of memory** (4 CPUs recommended because the start of the services is CPU-bound). The limits were not load-tested.

## 8. Compose files

| File | Purpose |
|---|---|
| `docker-compose.yaml` | the full local stack without any account: moto and Envoy (default, `make up`) |
| `localstack-docker-compose.yaml` | the same services on LocalStack with AWS API Gateway (`make up STACK=localstack`) |
| `compose.debug.yml` | adds debugpy; used only with `make up-debug` (not a `docker-compose.override.yml`, which would be applied silently) |
| `compose.test.yml` | a throwaway PostgreSQL for the database tests (`make test`) |

There is no production compose file on purpose: production runs on Kubernetes (section 11).

## 9. Debug mode [fact]

`make up-debug` starts the same stack with the `debug` target of each Dockerfile. The service runs as `python -m debugpy --listen 0.0.0.0:5678 -m uvicorn app.main:create_app`; the debugger port is published on the loopback address only (`127.0.0.1:5678` commerce, `5679` entitlement, `5680` plant-care, `5681` expert-consultation). Attach with a "Python Debugger: Remote Attach" configuration and map `services/<service>` to `/srv/services/<service>`. The production image does not contain `debugpy` (checked: `import debugpy` fails there).

## 10. Metrics

Measured on 2026-12-04 on one machine (Docker 29.9.2, `linux/arm64`, 12 CPUs and 7.65 GiB for Docker, warm base-image cache), one run each. "Before" is the commit before the layered build (`a48b492`), "after" is `origin/main`.

| Metric | Before | After |
|---|---|---|
| Image size: commerce, entitlement, plant-care, expert-consultation | 420, 420, 424, 423 MB | 272, 272, 275, 273 MB |
| Image size, debug target (commerce) | n/a | 304 MB |
| Build without cache: commerce, entitlement, plant-care, expert-consultation | 18.5, 12.4, 9.4, 8.9 s | 12.0, 12.4, 10.6, 13.9 s |
| Rebuild after a change in the code: commerce, plant-care | 7.8, 7.3 s | 4.2, 3.9 s |
| Rebuild with nothing changed (commerce) | n/a | 0.8 s |
| Cold start of the whole stack to every container healthy (images built, empty databases) | n/a | 73 s and 89 s (two runs) |
| Start of the debug stack | n/a | 80 s |

Notes: `--no-cache` does not clear the BuildKit cache mount of `uv`, so the packages come from that cache; the build times of the services differ by a few seconds between runs, so the sizes and the rebuild after a code change are the meaningful numbers. These cold starts were measured on the LocalStack variant and are dominated by its provisioning, which was not timed separately.

Resource use at rest, 45 s after the start (memory against the limit): commerce 89 MiB of 256, entitlement 88 of 256, plant-care 106 of 512, expert-consultation 99 of 256, databases 26-29 of 256, LocalStack 519 of 2048 MiB. CPU is below 1% except for the first minute, when the services start.

## 11. What exists at the Kubernetes level [kubernetes]

The same images run on EKS. Several production-readiness items of the criterion are implemented there and not in compose:

| Item | Where |
|---|---|
| Resource requests and limits, startup, liveness and readiness probes (`/health/live`, `/health/ready`), non-root, read-only root filesystem, dropped capabilities, `seccompProfile: RuntimeDefault`, graceful stop (`terminationGracePeriodSeconds`, `preStop` sleep), PodDisruptionBudget, rolling update with `maxUnavailable: 0` | GitOps repository: `charts/growpath/values.yaml` and `templates/deployment.yaml` |
| Secrets from AWS Secrets Manager, no secret in an image or in Git | GitOps repository: External Secrets (`templates/externalsecret.yaml`, `platform/apps/external-secrets.yaml`) |
| Database migrations as a job before each rollout | GitOps repository: `templates/migration-job.yaml` |
| Registry: immutable tags, scan on push, a lifecycle rule that keeps the last 20 images (automatic removal of old images) | infrastructure repository: `infra/03-prod/ecr.tf` |
| Multi-architecture images (`linux/amd64` and `linux/arm64`), built on native runners | this repository: `.github/workflows/release-images.yml` |

## 12. Mapping to the criterion

### 12.1 Minimum

| Requirement | Where it is implemented | How to check |
|---|---|---|
| Dockerfile per service | `services/<service>/Dockerfile` (4) | `ls services/*/Dockerfile` |
| Layer order, unchanging first | dependencies layer before the code, section 4 | edit a file in `services/commerce/app` and `docker compose build commerce`: the dependency layers come from the cache |
| `.dockerignore` | `.dockerignore` | open the file |
| Settings through ENV | `environment:` in compose, `.env`, section 6 | `docker compose config` |
| Volumes for persistent data | `<service>-db-data` volumes | `docker volume ls`, then `make down` and `make up`: the data stays |
| Ports (`EXPOSE`) | `EXPOSE 8000` in each Dockerfile | `docker image inspect growpath/commerce:dev` |
| Size: backend under 1 GB | 272-275 MB | `docker images growpath/*` |
| Cache and build tools removed, multi-stage | `builder` stage, cache mount, no compiler in `runtime` | `docker history growpath/commerce:dev` |
| No secrets in images | variables arrive at run time; `.env` is git-ignored | `docker history`, `grep` the repository |
| Non-root | `USER app`, UID 10001 | `docker compose exec commerce id` |
| Versioned images, no `latest` | `${IMAGE_TAG:-dev}`, pinned bases | `docker compose config` |
| Compose for local deployment, one command | `docker-compose.yaml`, `make up` (no account or token) | `make up` |
| `depends_on` | `condition: service_healthy` | `docker compose config` |
| Isolated networks | `backend` and four internal `<service>-db-net` | `docker network ls`; a service does not resolve another service's database |
| `.env` and `.env.example` | `.env.example` | open the file |
| README with a run guide | `README.md`, section "Run it" | |
| Description of each image, ENV list, diagram, requirements | sections 4, 6, 3, 7 | |

### 12.2 Maximum (blocks)

| Block | What exists |
|---|---|
| Advanced optimization | Layer caching documented (section 4); a cache mount and BuildKit cache in CI; registry cleanup by an ECR lifecycle rule [kubernetes]; no custom base image, no distroless or Alpine for the services [gap] |
| Production-ready | Healthchecks for every long-running container; memory and CPU limits; graceful stop through `exec uvicorn`; `restart: unless-stopped`; JSON logs on stdout |
| Extended configuration | `compose.debug.yml` and `compose.test.yml`; Docker secrets and network policies are not used in compose [gap]; secrets come from Secrets Manager in Kubernetes [kubernetes] |
| Monitoring and debugging | Debug mode with debugpy (section 9); metrics in section 10; no Prometheus metrics and no central log storage [gap] |

## 13. Known gaps [gap]

1. **Docker secrets or an external vault** are not used locally: passwords (and the LocalStack token of that variant) come from `.env` (git-ignored). In production the secrets come from AWS Secrets Manager through External Secrets.
2. **Network policies** do not exist (the compose networks isolate the databases only); a Kubernetes `NetworkPolicy` template is planned in the GitOps repository.
3. **Prometheus metrics** and central logging are not implemented (the services expose no `/metrics`; logs are JSON on stdout).
4. **PostgreSQL, moto, Envoy and LocalStack** run without `read_only` and `cap_drop`; the long-running ones have memory and CPU limits and restart policies. moto and LocalStack have no volume on purpose: the provisioning expects an empty state.
5. **No custom base image**, and the services use `python:3.12-slim` and not distroless or Alpine.
6. **No image scan or Dockerfile linter in CI**; the registry scans images on push [kubernetes].
7. **No `HEALTHCHECK` instruction** in the Dockerfiles: the checks are in compose, and Kubernetes probes replace them in production.
8. **Limits were not load-tested**, and the minimum host requirements in section 7 are estimates derived from the idle measurements.
