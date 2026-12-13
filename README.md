# diploma-growpath-backend

Backend of **GrowPath**, a guided hobby plant-growing platform: a physical starter pack, a multimodal
AI assistant that diagnoses plant problems, and a quota-based escalation path to a live botanist.
Bachelor diploma project (European Humanities University, Computer Science). This repository is
assessed against the **Microservices** criterion: four business services, one database each, an API
Gateway, and a message broker, all started with one command.

- Architecture, decomposition rationale, diagrams: [`docs/architecture.md`](docs/architecture.md)
- Current architecture diagrams (request path, events, AI and knowledge base, deployment, local run): [diagrams.net](https://app.diagrams.net/#G1h2X2_9vnHIsQTeWAgH4zLdm0ft9QV_U8%23%7B%22pageId%22%3A%22GvNZtRUOAOG0P9mNd5n6%22%7D)
- Script of the live walkthrough: [`docs/demo-script.md`](docs/demo-script.md)
- Contracts: [`contracts/`](contracts) (OpenAPI per service, AsyncAPI for events)

## Run it

Prerequisites: Docker with Compose. **No account and no token are needed**: the default stack uses
[moto](https://github.com/getmoto/moto) in place of AWS (Cognito, SQS, SNS, S3) and Envoy as the API
gateway. For the verification and demo scripts also `curl`, `jq`, `python3` and the AWS CLI (it only
talks to `localhost:4566`).

```bash
cp .env.example .env          # make up does this too if .env is missing
make up                       # builds and starts everything, waits until it is healthy
make verify                   # checks gateway, authorizer, routes, SNS to SQS to DLQ, health
make demo                     # narrated end-to-end scenario through the gateway
make down                     # stop the stack
```

A second compose file runs the same services on **LocalStack**, with AWS API Gateway instead of
Envoy (the variant the Microservices criterion was defended with; it needs a LocalStack auth token in
`.env` as `LOCALSTACK_AUTH_TOKEN`): add `STACK=localstack` to the make targets, for example
`make up STACK=localstack` and `make verify STACK=localstack`.

No secret is committed: `.env` is git-ignored and `.env.example` lists variable names and throwaway local
values only. The database passwords in `.env.example` are local-only values.

`make demo` runs every act. To run one: `make demo ACT=auth` (also `purchase`, `diagnosis`,
`escalation`, `resilience`). `DEMO_PAUSE=1 make demo` waits for Enter between steps. The demo creates a
fresh Cognito user on every run, so it can be repeated. Its resilience acts stop and start the project's
own `entitlement` and `expert-consultation` containers and restore them even when a step fails.

### Services

| Service | Port | Responsibility | Own data |
|---|---|---|---|
| `commerce` | `127.0.0.1:8001` | Catalog, orders with mocked payment, first-purchase discount; publishes `order.placed` | `catalog_items`, `catalog_item_labels`, `orders` |
| `entitlement` | `127.0.0.1:8002` | Tier (computed from the last 30 days of paid orders, never stored) and AI and expert quotas with reserve, commit, release | `placed_orders`, quota reservations |
| `plant-care` | `127.0.0.1:8003` | Journal, updates and photos, AI diagnosis behind a model adapter, escalation to an expert, care chat over a knowledge base | 10 tables (journals, updates, diagnoses, escalations, knowledge base, chat) |
| `expert-consultation` | `127.0.0.1:8004` | Expert tickets with a state machine, expert answers, ticket expiry | `tickets`, `answers` |

Each service has its own PostgreSQL 16 container (`commerce-db`, `entitlement-db`, `plant-care-db`,
`expert-db`; not published to the host). The service ports are for health checks and debugging.

### Containers

Every service has its own Dockerfile (multi-stage, non-root, about 270 MB), and the stack runs from one compose file:
the database data lives in named volumes (`make down` keeps it, `make reset` deletes it), each database sits on a
private network shared with its service only, and the application containers have a read-only root filesystem,
dropped capabilities, memory and CPU limits and a restart policy. `make up-debug` starts the services under
`debugpy` (see `compose.debug.yml`). The host needs Docker with about 2 CPUs and 4 GiB of memory (6 GiB recommended).
Images, containers, variables, metrics and the table of the criterion are in [`CONTAINERIZATION.md`](CONTAINERIZATION.md).

The product API is reached **through the gateway**, with a Cognito ID token in the `Authorization`
header (three read-only routes are public, see below):

```
http://localhost:8080/v1/<path>                                              # default stack, Envoy
http://localhost:4566/restapis/<api-id>/v1/_user_request_/v1/<path>          # STACK=localstack
```

Public routes (no token): `GET /items`, `GET /items/{slug}` (commerce) and `GET /plants/{slug}` (plant-care).
Everything else is behind Cognito: `POST /orders` (commerce); `/journals/...`, `/updates/{id}/...` (plant-care);
`GET /me/entitlement` (entitlement); `/expert/tickets/...` (expert-consultation). The entitlement quota API
is internal and has no route. The demo catalog is 15 plant packs (one per PlantSolve plant, `<Species> Starter Pack`)
and two sensors; every item has a `slug`, and `plant_slug` (equal to `slug` for a pack, `null` for a sensor)
links a pack to its plant profile. The plant page calls `GET /items/{slug}` and `GET /plants/{slug}` in parallel and
renders each block on its own, so an order can be placed even when plant-care is down. Test users (local stacks only): `check@growpath.test`, the expert
`expert@growpath.test` and the admin `admin@growpath.test` (password from `ROOT_ADMIN_PASSWORD`); see `scripts/verify-localstack.sh` and `infra/localstack/init/ready.d/01-provision.sh`.

### Model provider

plant-care calls the vision model through an adapter selected by `PLANT_CARE_MODEL_PROVIDER` in `.env`:

| Value | Use |
|---|---|
| `mock` (default in `.env.example`) | Deterministic answers, no network or key; `PLANT_CARE_MODEL_MOCK_BEHAVIOR` (`complete`, `clarify`, `unavailable`, `malformed`, ...) scripts a specific outcome. Use it for demos and to show failures |
| `openrouter` | Live answers; needs `PLANT_CARE_OPENROUTER_API_KEY` and `PLANT_CARE_OPENROUTER_MODEL` in `.env` (never committed) |
| `bedrock` | Production: Amazon Nova 2 Lite through the Converse API (`PLANT_CARE_BEDROCK_MODEL_ID`, `eu.amazon.nova-2-lite-v1:0`). The answer is a forced tool call whose schema is the answer model, reasoning effort is configurable (`off`, `low`, `medium`, `high`; `low` by default) and `PLANT_CARE_DIAGNOSIS_SAMPLES=3` runs three parallel samples whose agreement decides whether one cause dominates. The local compose stack does not pass the Bedrock settings because it never calls real AWS |

The demo prints which provider is active. With a live provider the diagnosis outcome depends on the model
and on network conditions; a failure shows as the `degraded` fallback, which is also what the architecture
promises (see below).

### Care-chat knowledge base

The care chat in plant-care answers from a knowledge base held in the plant-care database
(`kb_documents`, `kb_sections`). Its content is open data from [PlantSolve](https://www.plantsolve.com/):
15 plants (the list is `services/plant-care/app/knowledge_import/plantsolve_plants.txt`), 5 problem
records and 143 blog articles about plant care and problems (the list is `plantsolve_blogs.txt`: business,
services, buying, styling, hydroponics, garden beds and moving articles were left out), fetched from the static
JSON API `https://www.plantsolve.com/api/v1/`. The import makes one request every two seconds, so the first run
takes about six minutes. The same import fills the plant
profiles served by the public `GET /v1/plants/{slug}`; the plants file maps the PlantSolve slug, our slug and the
species, and the species must match `plant_species` of the catalog pack. `make up` runs the import (and the image
upload) after the stack is healthy; if it could not (no internet, no `uv`), run `make import-kb` yourself. Until it
has run, the endpoint answers `404`.

**Licence and attribution.** PlantSolve `/api/v1/*` is licensed
[CC BY 4.0](https://www.plantsolve.com/terms/) (section 4), which requires visible attribution and a link
to the record. Each source cited in a chat response has a `document_title` ending with `(PlantSolve)` and a
`source_url` pointing at the PlantSolve page of that plant. Problem records have no page of their own on
the site, so their `source_url` is the PlantSolve dataset page (`/dataset/`). The frontend shows "PlantSolve, CC BY 4.0" with a
link to `source_url` for URLs on `www.plantsolve.com`. PlantSolve images and all non-API content (site
design, code, calculators) are not open and are not used. The plant profile response carries `sources`
(`name`, `url`, `license`: PlantSolve, the link to the record, CC BY 4.0), and the frontend shows that link.

**Run it locally.** The import is a one-shot command, separate from `make up`, and needs internet access
from the container:

```bash
make up                          # the stack must be healthy first (migrations done)
make import-kb                   # fetch, convert and store
make import-kb ARGS=--dry-run    # show what would change, write nothing
```

It runs `python -m app.knowledge_import` in a `kb-import` container (compose profile `import`) built from
the plant-care image, against the plant-care database only. It is idempotent: a re-run changes nothing
unless the source changed, and documents that are no longer in the list are reported, never deleted.

An empty knowledge base is a normal state, not an error: the chat answers that the topic is not in the
knowledge base, and the question still spends one AI quota unit. plant-care never waits for the import.

**Running it in Kubernetes.** Use the same image and command as a Job: once after install (for example a
Helm post-install hook or an Argo CD PostSync hook), and as a CronJob for refreshes (for example weekly).
The service never waits for either, and an empty knowledge base does not fail readiness. No Kubernetes
manifests are in this repository (EKS is out of scope here); this paragraph describes how the same
container would be run.

**Production: Bedrock Knowledge Base.** In production the chat retrieves from an Amazon Bedrock Knowledge Base
whose vectors live in Amazon S3 Vectors (Titan Text Embeddings V2, 1024 dimensions, cosine). The adapter is chosen
with `PLANT_CARE_RETRIEVER_PROVIDER`: `pg` (default, the PostgreSQL full-text search above) or `bedrock_kb`
(needs `PLANT_CARE_KB_ID`). `bedrock_kb` calls `Retrieve` (never `RetrieveAndGenerate`: the answer is built by
the service itself, so the answer schema, the list of used sections and the citation check stay ours), filters
on the plant species of the journal plus general sections, and drops matches scoring below
`PLANT_CARE_CHAT_KB_MIN_SCORE` (0.7: unrelated questions scored about 0.55 and relevant ones 0.85 and above in a
probe, a small sample to be recalibrated). When the knowledge base does not answer the chat returns `503`
before any quota is reserved.

`python -m app.knowledge_export` copies the sections from the database to the documents bucket (one text
object and one metadata file per section) and starts an ingestion job. It sends only objects that changed
(compared by ETag), starts no job when nothing changed, and the knowledge base embeds only new or changed
documents, so a repeated run is cheap. Each metadata file carries the species and the citation fields
(title, heading, URL, source, licence) and must stay under 1024 bytes, which the knowledge base enforces by
silently ignoring a larger file; the exporter shortens titles and headings to fit and refuses a section whose
URL does not. It needs `PLANT_CARE_KB_DOCUMENTS_BUCKET`, `PLANT_CARE_KB_ID` and `PLANT_CARE_KB_DATA_SOURCE_ID`
besides the database, and is not part of `make up` (the local stack never calls real AWS).

PostgreSQL still holds the sections as the staging copy that the exporter reads. Moving the import to write the
documents straight to S3, and dropping `kb_documents`, `kb_sections` and the `pg` adapter, is decided and not
built yet.

### Catalog images

Item pictures live in a separate public-read S3 bucket, `growpath-media` (the policy allows reading
objects only, never listing the bucket). The file name is the item `slug`: `<base>/<slug>.webp`, one
format (WebP, always 4:5 portrait, at most 1000 x 1250 px and never enlarged; a tall picture with plain
sides is widened, a wide one is cut at the sides). An item without a picture answers 404 and the
client shows a placeholder; the catalog API does not carry an image field.

[`media/catalog-images.csv`](media/catalog-images.csv) is the only list of images, with the columns
`slug, url, author, license, page`. `url` is an https link to download, or a file under
`media/source/` (stock sites that do not allow downloads by link; those originals are git-ignored).
`page` is the source page of the photo; it may be empty for pictures generated by the project author
(licence `Generated by the project author`, author `AI generated`). Otherwise only licences that allow
commercial use are accepted: CC0, public domain, CC BY, CC BY-SA and the free licences of Pixabay,
Pexels and Unsplash. The upload writes a `credits.json` next to the images with the author, licence and
source page of every image; the client shows them.

```bash
make catalog-images             # uploads to the local S3 (needs uv; creates nothing outside the bucket)
make client-env                 # prints VITE_MEDIA_BASE_URL=http://localhost:4566/growpath-media
```

The script is idempotent: an image is uploaded again only when its source or the processing changed.
Against real S3, run it without `AWS_ENDPOINT_URL` and with the normal AWS credential chain
(`AWS_PROFILE` or a role; keys are never stored here), choosing the bucket with `--bucket` or
`MEDIA_BUCKET`: `uv run --script scripts/upload-catalog-images.py --bucket my-media-bucket`. The
public URL there is `https://<bucket>.s3.<region>.amazonaws.com/<slug>.webp` (or the CloudFront
domain in front of the bucket). On real S3 the bucket needs the same read-objects-only policy, and
"Block public access" turned off for it.

### Tests

```bash
make sync          # create .venv with all services and dev tools (uses uv)
make lint          # ruff check and format check
make test-unit     # unit and contract tests, no database, coverage gate 70% per service
make test-db-up    # throwaway PostgreSQL 16 for the DB tests (compose.test.yml)
make test          # everything including DB tests (starts the test database itself)
make test-db-down
make contracts     # regenerate contracts/openapi/*.yaml from the apps (commit the diff)
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml), GitHub Actions) runs on every pull request and on `main`:
`ruff check` and `ruff format --check`, the library tests, and for each of the four services the unit, contract and
DB tests (PostgreSQL 16 service container) with the 70% coverage gate. The contract tests fail when an OpenAPI
file is out of date with the app.

## Where each requirement is implemented

| Requirement | Status | Where | See it live |
|---|---|---|---|
| At least 3 business services with separate domains | Done (4) | [`services/`](services); rationale in [`docs/architecture.md`](docs/architecture.md#3-decomposition-rationale) | `docker compose ps` |
| Own database per service | Done | One Postgres container per service in [`docker-compose.yaml`](docker-compose.yaml); Alembic migrations in `services/*/migrations`; no cross-service access | `docker compose ps` shows four `*-db` containers |
| Architecture diagram, decomposition rationale, deployment diagram | Done | [`docs/architecture.md`](docs/architecture.md) (context, deployment, sequence diagrams); the current diagrams are on [diagrams.net](https://app.diagrams.net/#G1h2X2_9vnHIsQTeWAgH4zLdm0ft9QV_U8%23%7B%22pageId%22%3A%22GvNZtRUOAOG0P9mNd5n6%22%7D) | |
| Service contracts | Done | [`contracts/openapi/`](contracts/openapi) (4 files), [`contracts/asyncapi/growpath-events.yaml`](contracts/asyncapi/growpath-events.yaml); contract tests `services/*/tests/unit/test_contracts.py`, `test_event_contracts.py` | `make test-unit` |
| Health endpoints | Done | `/health/live` and `/health/ready` in every service (`app/api/health.py`); ready checks the database and the consumed SQS queues | `make verify` (section 9), demo act 0 |
| Logs with correlation ID | Done | JSON logs from [`libs/observability`](libs/observability); gateway `$context.requestId` becomes `X-Correlation-Id`, forwarded in HTTP calls and SNS attributes | Demo act 4 prints one id across three services; or `docker compose logs` and `jq` ([how](docs/architecture.md#9-observability)) |
| API Gateway: routing | Done | [`infra/gateway/envoy.yaml`](infra/gateway/envoy.yaml) (default stack); [`infra/localstack/init/ready.d/01-provision.sh`](infra/localstack/init/ready.d/01-provision.sh) (AWS API Gateway) | `make verify` (section 4) |
| API Gateway: authorization | Done | Cognito JWT authorizer on every route except the public read-only ones (`GET /items`, `GET /items/{slug}`, `GET /plants/{slug}`); identity headers set from claims, overwriting client values; experts group check in expert-consultation | `make verify` (sections 3 and 5), demo act 1: `401` without a token (the catalog is `200`), forged `X-User-Groups` gets `403` |
| API Gateway: rate limit | Done | Token bucket in [`infra/gateway/envoy.yaml`](infra/gateway/envoy.yaml), answers `429`; the AWS stage declares 2 rps in `01-provision.sh`, which LocalStack does not enforce | a burst in `make demo` |
| Message broker | Done | SNS topic at the publisher, SQS queue per subscriber, five events: `order.placed`, `escalation.requested`, `ticket.created`, `ticket.answered`, `ticket.cancelled` ([table](docs/architecture.md#5-asynchronous-interaction)) | Demo acts 2, 4, 5b |
| Dead-letter queues, idempotent consumers, at-least-once publishing | Done | `maxReceiveCount = 2` DLQ per queue; idempotent handlers; published-at flag plus repeater in commerce, plant-care and expert-consultation instead of an outbox table | `make verify` (section 7), demo acts 5b and 5c |
| Resilience: timeouts, retries with jitter | Done | [`services/plant-care/app/resilience.py`](services/plant-care/app/resilience.py), [`quota.py`](services/plant-care/app/quota.py), settings in `config.py` | |
| Resilience: circuit breaker, bulkhead, fallback | Done | `CircuitBreaker` (entitlement and model), [`llm/guard.py`](services/plant-care/app/llm/guard.py) bulkhead, `degraded` and `diagnosis_pending` fallbacks, `503` with `Retry-After` | Demo act 5a: entitlement stopped, breaker opens, `503` with `Retry-After`, recovery |
| Distributed tracing | Consciously skipped | Correlation IDs in structured logs instead; see [architecture, observability](docs/architecture.md#9-observability) | |

## Known limitations

### Rate limiting at the API Gateway

The gateway is configured with a stage-level throttle (`rateLimit=2`, `burstLimit=2`, see
`infra/localstack/init/ready.d/01-provision.sh`). LocalStack stores this setting but does not enforce
it, so no `429` is produced locally. The LocalStack documentation states this explicitly: stage and
method throttling "have no effect", and usage plans validate API keys but "do not enforce throttling
or quota limits". We confirmed it by experiment: 30 rapid authorized requests all returned `200`, both
with the stage throttle and with a usage plan plus API key (which did enforce the key, `403` without it).

What the gateway does enforce locally: routing, Cognito JWT authorization (`401` without or with an
invalid token) and `X-Correlation-Id` injection from `$context.requestId`.

On real AWS API Gateway the same configuration returns `429`. Rate limiting is therefore declared
at the gateway and is **not demonstrable locally**. The service-side fallback (a per-user rate limit
middleware returning `429` as RFC 7807) is **not implemented**; it will be added only if a demonstrable
limit is required. Nothing in this repository claims a working `429`.

### Roles, closed sign-up and the admin API

A user has exactly one role, which is a Cognito group: `users` (customer), `experts`, `admins`. Sign-up is
closed (`AllowAdminCreateUserOnly`); an admin creates users and sets their passwords, because there is no
email. The root admin `admin@growpath.test` is created by the provisioning script from `ROOT_ADMIN_PASSWORD`
in `.env` (empty: no admin user). Experts and admins cannot buy, keep journals, chat, diagnose or escalate:
the services answer `403` on those routes, not only the client. Admin endpoints (`/v1/admin/users`: list,
create, change role, disable/enable, reset password) and `GET /v1/me` (the role of the caller) live in
`expert-consultation` and call the Cognito Admin API.

The gateway maps `cognito:groups` to `X-User-Groups`, but a mapped header replaces the client's value
only when the claim has a value. A token without the claim would let a forged `X-User-Groups` through.
That is why every user must have a group; the admin API always assigns one, and the services also require
the group (a user without one gets `403` everywhere). LocalStack does not enforce closed sign-up (real
Cognito does): a self-signed-up user stays unconfirmed, cannot sign in and has no group. Disabling a user does
not revoke tokens already issued; they expire within the hour.

### Other notes

- **LocalStack (`STACK=localstack`):** the API Gateway invoke URL is the LocalStack form shown above, not an AWS URL. The
  state of LocalStack is not persisted: after a LocalStack restart the init script runs again. The
  ids a client needs are fixed (LocalStack `_custom_id_`): API `growpath` (so the invoke URL is
  `http://localhost:4566/restapis/growpath/v1/_user_request_/v1/<path>`), user pool
  `us-east-1_growpath`, app client `growpathclient`, CloudFront `growpathspa`
  (`http://growpathspa.cloudfront.localhost.localstack.cloud:4566/`). The stored data is not:
  uploaded images and the frontend build must be uploaded again (`make up` does the images; run
  `make deploy-frontend` yourself), and the Cognito users are created again by the init script.
- **Expiry is not live-demonstrable:** a ticket expires 72 hours after creation (an author's assumption);
  `ticket.cancelled` and the quota release are covered by tests (`services/expert-consultation/tests`).
- **Care chat** over the knowledge base exists in plant-care (`/journals/{id}/chat/turns`) but is outside the
  microservices walkthrough.
- **Tracing is skipped** on purpose; correlation IDs in structured logs are the supported way to follow a request.
- **Scope:** the local stacks use moto or LocalStack only; no real AWS account is touched.
- **moto keeps its state in memory:** the one-shot `provision` container recreates users, queues and
  buckets on each start, and the user pool id changes with them (`make client-env` prints the ids).

## Development

Python dependencies are managed with [uv](https://docs.astral.sh/uv/) as one workspace: a single
`uv.lock` pins every package for all services, and Docker images are built from it with
`uv sync --frozen`. Layers in every service: `api/` to `service/` to `repository/` to `models/`.
