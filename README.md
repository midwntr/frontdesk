# FrontDesk

A Hindi-English voice booking agent for a clinic front desk. It books, moves and cancels appointments, handles interruptions, resolves ambiguous Hindi date words, and hands off to a person when it is unsure. The agent logic, state machine, database constraints and evaluations run offline; speech and LLM providers sit behind interfaces so they can be swapped.

## Problem

A clinic misses calls. FrontDesk answers in Hindi-English, collects a name, date and time, reads the real date back, and only writes after a spoken confirmation. It never gives medical advice and uses synthetic data only.

## Architecture

```text
browser (Web Speech API)            FastAPI                 SQLite / PostgreSQL
        |                              |                            |
        |  text / voice turn           |                            |
        +----------------------------> /sessions/{id}/turn          |
                                       |                            |
                                       v                            |
                                 Agent (text)                      |
                                       |                            |
                     +-----------------+-----------------+          |
                     |                                   |          |
                     v                                   v          |
              RuleLLM / OpenAILLM              state machine        |
             (LLM interface)                    + guarded tools     |
                                                     |              |
                                                     +-------------> appointments
                                                     |               partial unique
                                                     v               index on active slot
                                              find_slots / book /
                                              reschedule / cancel / handoff

audio path:  STT interface -> Agent -> TTS interface
             MockSTT/MockTTS (offline) or HttpSTT/HttpTTS (env-configured)
             barge-in detector cancels pending TTS output
```

The state machine, not the model, decides what is allowed. A booking needs `patient_name`, `date`, `time`, a confirmation that was actually delivered, and a caller `yes`. Writes carry idempotency keys and the database has a partial unique index on `(doctor, date, time) WHERE status = 'booked'`, so concurrent requests for one slot produce one booking.

## Quickstart

No API key is needed for tests or evals. Python 3.12+ is expected; the core and evals use the standard library only.

```bash
python3 -m unittest discover -s tests -v
python3 evals/run_evals.py --text-only
python3 evals/run_evals.py --audio-only
python3 -m frontdesk.cli demo
```

Run the web demo:

```bash
python3 -m pip install -r requirements.txt
python3 -m frontdesk.cli serve
# open http://127.0.0.1:8000
```

`make test`, `make eval-text`, `make eval-audio`, `make eval`, `make demo` and `make api` wrap the same commands.

## Results

Every number below is printed by `evals/run_evals.py` in this repository.

### Text logic: 50 scripted conversations

```text
cases: 50
passed: 50
task_success: 1.0
wrong_booking_cases: 0
wrong_booking_rate: 0.0
correct_handoff_rate: 1.0 (7 handoff cases)
```

Categories: booking, cancel, reschedule, ambiguous dates, corrections, interruptions, noise, silence, taken slots, off-topic, emergencies. Task success is judged by the final database state, not by what the agent said.

### Audio: 20 synthetic cases, before and after tuning

Audio is simulated by deterministic mock STT/TTS adapters. These are not owner-recorded human calls.

| metric | before | after |
|---|---|---|
| task success | 0.0 | 1.0 |
| entity error rate (name/date/time) | 0.3333 (20/60) | 0.0 (0/60) |
| errors by entity | name 10, date 6, time 4 | name 0, date 0, time 0 |
| latency p50 total | 341.96 ms | 218.84 ms |
| latency p95 total | 342.71 ms | 218.97 ms |
| average cost per call | $0.001480 | $0.001848 |

Tuning was: vocabulary fixups for names and date/time words, faster STT, and an earlier TTS first chunk.

### Latency by stage (after tuning, mock speech)

| stage | p50 | p95 |
|---|---|---|
| STT | 110.00 ms | 110.00 ms |
| agent (local logic) | 0.44 ms | 0.57 ms |
| TTS first chunk | 108.40 ms | 108.40 ms |
| total, end of speech to first audio | 218.84 ms | 218.97 ms |

The STT and TTS numbers are the mock adapter latency model; only the agent stage is measured. They show where a real deployment would spend time, not a production benchmark.

## Design Q&A

- **Where does latency go?** In the mock pipeline, STT and TTS first-chunk latency dominate (110 ms and 108 ms); local booking logic is under 1 ms. Cutting TTS chunk size and STT latency is what moved p95 from 342.71 ms to 218.97 ms.
- **How do you tell an interruption from noise?** A barge-in needs sustained speech probability while the agent is speaking (`BargeInDetector`). Background noise has energy but low speech probability, so it does not cancel output.
- **Why a state machine instead of one prompt?** The model proposes; the state machine disposes. Required fields, delivered confirmation and database constraints are enforced outside the model, so a prompt mistake or an interrupted confirmation cannot write a booking.

## Limitations

- Speech is mocked for the offline eval. `HttpSTT`/`HttpTTS` adapters exist for real endpoints, but no real speech provider was benchmarked here.
- The 20 audio cases are synthetic; the spec's owner-recorded, multi-speaker audio set was not produced.
- No real phone numbers or WebRTC telephony; the browser demo uses the Web Speech API.
- PostgreSQL is the deployment backend in `docker-compose.yml`, but this environment has no PostgreSQL or Docker daemon, so the compose stack was not run. SQLite is used locally with the same schema and unique-index guarantee.
- The cost model uses illustrative per-unit prices, not vendor quotes.
- The 2-minute call video deliverable was not produced.
- The LLM is a deterministic rule parser by default; the OpenAI adapter is optional and untested offline.

## Resume bullet (from scripts only)

Built a Hindi-English voice booking agent with 219 ms p95 mock-pipeline response time and 100% task success over 50 scripted scenarios.

## License

MIT. See `LICENSE`.
