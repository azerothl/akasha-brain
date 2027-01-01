# RED-inspired benchmark v1 — 1 January 2027

Refs [#40](https://github.com/azerothl/akasha-brain/issues/40),
[Model #147](https://github.com/azerothl/akasha-model/issues/147) and
[Model PR #148](https://github.com/azerothl/akasha-model/pull/148).
Primary reference: Lin & Zhang, [Retrieve, Expand, Decide](https://arxiv.org/abs/2612.51072v1),
31 December 2026. **This is an original synthetic stress corpus, not LoCoMo
or a reproduction of the paper's scores.**

## Protocol

997 independent synthetic worlds (250 personal multisession, 250 document
fragments with provenance links, 249 historical/corrected observations, 248
missing/erased/out-of-scope evidence); 200 different calibration worlds
(50/family). The optional exporter uses 400 training + 100 validation worlds
with distinct split seeds and no test/calibration export. Train and validation
may generate two menus per world; the same world cannot cross a split.
Worlds share templates: these are controlled stress tests, not 997 diverse
natural user tasks. Document fragments are represented as facts in G18,
not the full production document ingestion pipeline.

All arms use actual ConversationMemory admission, session/scope/valid-time and
erasure checks, an equal budget of two final excerpts and a common exact-key
structured reader. The reader only emits a complete answer if both requested
slots occur in delivered evidence; it does not generate free text. Therefore
zero false answers on missing cases is not evidence that an unconstrained LLM
would behave safely. Original records are not overwritten by the runner;
snapshot equality is checked on every delivery. No production data is read.

- Hybrid: existing rank() FTS5 + provenance graph, optionally local embeddings.
- Classical rerank: same FTS/optional vector retrieve pool, lexical normalized
  overlap, then two excerpts.
- RED-Direct: same retrieve pool, typed joint choice with explicit abstention.
- RED-Compose: same retrieve then bounded same-source/explicit-mention expansion,
  up to six candidates, identical joint choice and reader.

Calibration-only threshold targets at most 5% empirical answered-error on the
calibration split; no positive coverage means abstain on test. This is not a
statistical risk guarantee. ECE and Brier measure exact bundle selection, not
general permission quality. Report raw as well as thresholded accuracy.
Recall is micro-averaged over original relevant visible proof IDs, including
partial proofs on missing cases; completeness is over answerable cases.

## Measured local run (no embeddings, no checkpoint)

CPU Linux x86_64, Python 3.12.16. Brain base
`6462d7792eeaf3008dc13775bbc65c950f845fd6`.
The actual 997 + 200 worlds were executed on both deterministic baselines.
The Model arms were **not run** in this environment (no torch or eligible
checkpoint); no estimate, substitute or paper result is supplied.

| Test metric (997 cases) | Hybrid without embeddings | Classical rerank |
|---|---:|---:|
| Structured exact accuracy | 37.41% | 37.41% |
| Complete candidate pool (answerable) | 44.59% | 44.59% |
| Complete delivery (answerable) | 16.69% | 16.69% |
| Delivered source recall | 31.04% | 36.71% |
| Abstention | 87.46% | 87.46% |
| False abstentions | 624 | 624 |
| False answers on missing (structured reader) | 0 | 0 |
| p50 / p95 milliseconds | 11.69 / 25.34 | 11.59 / 25.45 |
| Model input/output tokens | 0 / 0 | 0 / 0 |
| CPU seconds (test queries) | 13.46 | 13.46 |
| Permission / observation violations | 0 / 0 | 0 / 0 |

Neither baseline supplies probabilities; Brier/ECE are unavailable. Peak
Python-traced heap across the run 3.22 MiB,
process peak RSS 35.21 MiB, total wall time including
fixture creation 87.71 s. Latencies include local
admission/re-admission and tracing overhead, not fixture build or model loading.
External API cost $0, energy/hardware/depreciation total not measured.
No GPU was used. Exact accuracy in both personal and document families is
0%; this is a negative result, not a production performance estimate.

## Measured component ablation (same 997 test worlds, no model)

| Pool metric | Retrieve only | Retrieve + Expand |
|---|---:|---:|
| Complete pool (answerable) | 44.59% | 55.67% |
| Source recall | 59.68% | 64.43% |
| Retrieve/expand mean ms (excludes host admission) | 0.769 | 0.781 |

This is a stage-only ablation, **not** RED-Direct or RED-Compose end-to-end.
No improvement on personal multisession is demonstrated: this expansion
is mostly provenance within documents, not a learned cross-session entity graph.

Split manifests:
- calibration: `f5fb9d4e1bf32a29fbc41f48d28715bc94c4b6d873ab5e45c8b7bf0280f93d95`
- test: `e8d5adcbb8206fa78a48e85aebecca05fcafd7369947254ba56093d8ce364a8c`

## Reproduce / complete

From Brain root, with the Model branch installed in the same environment:

```sh
python -m unittest discover -s tests -p test_red_benchmark.py -v
python -m bench.run_red_benchmark --output red-local.json
python -m bench.run_red_candidates --output red-pools.json
python -m bench.export_red_training --out red-data
```

With a proven local Tiny MASK checkpoint that has not seen calibration or test
worlds (or train one on exported train/validation using existing akasha-rlcd-train):

```sh
python -m bench.run_red_benchmark --checkpoint /path/to/checkpoint.pt --output red-real.json
```

Optional `--ollama-model NAME` uses installed local embeddings for all arms;
external service costs remain zero, but embedding token counts and service
resource use are not instrumented by the existing rank adapter.
The GitHub workflow pins the Model experiment commit and runs the actual
CPU Tiny pilot, Path A tests, and held-out benchmark. Read its measured artifact
only after successful execution; the workflow is not a claim of passing results.
Keep generated training data, checkpoints and per-case traces out of git.
Do not promote this experiment to production on the basis of the synthetic suite.
