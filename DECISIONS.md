# Decisions

## Voice framework: provider interfaces instead of Pipecat/LiveKit

The spec lists Pipecat or LiveKit Agents plus WebRTC. This environment has no Docker daemon, no browser automation, and no speech credentials, so neither framework could be run or verified here. I built `STT`/`TTS` protocols with deterministic offline adapters (`MockSTT`, `MockTTS`), optional HTTP adapters (`HttpSTT`, `HttpTTS`), a cancellable `VoicePipeline`, and a browser page that uses the Web Speech API for voice. A Pipecat or LiveKit transport can be added behind the same interfaces.

Rejected: shipping an unverified Pipecat/LiveKit integration that cannot be tested offline.

## Database: SQLite locally and in tests, PostgreSQL in deployment

The spec requires PostgreSQL. There is no PostgreSQL server in this environment, so I implemented one `Store` with a SQLite backend and a PostgreSQL backend selected by DSN, sharing the same schema and the same partial unique index:

```sql
CREATE UNIQUE INDEX ux_active_slot ON appointments(doctor, date, time) WHERE status = 'booked';
```

`docker-compose.yml` runs PostgreSQL 16 for deployment. The concurrency test (16 threads, one slot, one winner) runs against SQLite with WAL and a busy timeout. The PostgreSQL path is exercised only when a DSN and psycopg are available.

Rejected: an in-process lock for double booking. The database constraint is the source of truth, and idempotency keys make retries safe.

## State machine instead of one prompt

The model can only propose tool calls. `ConversationState` enforces required fields, a delivered confirmation, and a caller `yes` before `book` can write. This also makes "interrupted confirmations never write" a structural guarantee: an interruption clears `confirmation_delivered`.

## Date resolution

`kal` and `parson` are ambiguous in Hindi. Past-tense markers (`tha`, `gaya`, `yesterday`, ...) resolve them backwards; otherwise a booking context resolves them forwards. The confirmation reads the concrete date aloud ("Monday, 14 December 2026"). The clock and `Asia/Kolkata` timezone are injectable and fixed in tests.

## Interruption vs noise

Barge-in requires a sustained high speech probability while the agent is speaking. Noise can be loud but has a low speech probability, so it does not cancel output. TTS output is generated through a generation counter, so pending chunks are dropped after an interrupt.

## Evaluation

- 50 text cases judged by final database state, with metrics for task success, wrong bookings and correct handoff.
- 20 synthetic audio cases with deterministic STT corruptions, run before and after tuning to report entity error rate, p50/p95 latency and illustrative cost.
- The CI gate fails on task-success, wrong-booking, handoff, entity-error or p95 regressions.

Rejected: reporting vendor benchmark numbers. Everything in the README comes from `evals/run_evals.py`.

## Dependencies

`requirements.txt` pins the FastAPI stack versions verified in this environment. `psycopg` is installed by the Docker image because it is only needed for the PostgreSQL backend and is not available offline here; its version is a floor, not a verified pin.
