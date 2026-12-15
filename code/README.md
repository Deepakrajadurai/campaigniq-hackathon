# Campaign budget agent

## Run

Use Python 3.11 or newer with SQLite support. Extract the archive into `code/` beside the supplied `dataset/`. For a byte-for-byte reconstruction using the recorded responses of both local models, run this from the checkout root.

```sh
python code/main.py
```

The Windows Python launcher also supports `py -3.11 code/main.py`. For separate inputs use `python code/main.py --data PATH_TO_DATASET --output OUTPUT_PATH`. Keep the output outside the dataset. Offline reproduction rebuilds the case evidence, eligibility, optimizer, comparison and writing prompts, then checks each recorded response against the regenerated prompt hash and the permitted responses. Only the two model responses and their accounting come from the trace. The planner recomputes all numerical fields. A changed prompt stops reproduction. Use fresh inference when changing the task.

```sh
python code/test_solution.py
python code/test_corrective.py
python code/evaluation/main.py
python code/stress_test.py
```

The first two commands run calibration, adversarial and corrective tests. The third audits the existing root CSV and traces with the default folder layout. The fourth regenerates `evaluation/decision_audit.md`, which flags funded placements where one reclassified observation would breach the secondary limit at a fixed denominator. This sensitivity check uses no model calls. A failed invariant raises an exception. After correcting the code regenerate the complete run.

## Fresh inference

The corrected release ran both local models afresh on all 500 requests. Original live traces are retained in evaluation/live_traces.jsonl. The submitted CSV was regenerated using the verified responses of those two models. The rerun made zero new model calls. The usage report separates original inference from replay. Fresh inference including an independent semantic audit requires four downloads outside the submitted folder. No hosted model account or API billing is needed. The Python runner checks all three GGUF checksums before it loads them.

| Location under MODEL_DIR | Distribution |
|---|---|
| `bin/llama-server.exe` and adjacent libraries | [llama.cpp b13171](https://github.com/ggml-org/llama.cpp/releases/tag/b13171), Windows x64 Vulkan build. ZIP SHA-256 `71436f810fce3195ce5f90603184cc14da31f5401c60d1624ef8c723ff74a0cd` |
| `qwen.gguf` | [Qwen2.5 1.5B Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf) |
| `liquid.gguf` | [LFM2.5 1.2B Instruct Q4_K_M](https://huggingface.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF/resolve/8ed288026e23958ad9dfa92d53ed773a8eee7125/LFM2.5-1.2B-Instruct-Q4_K_M.gguf) |
| `phi.gguf` | [Microsoft Phi-4-mini-instruct Q4_K_M](https://huggingface.co/bartowski/microsoft_Phi-4-mini-instruct-GGUF/resolve/7ff82c2aaa4dde30121698a973765f39be5288c0/microsoft_Phi-4-mini-instruct-Q4_K_M.gguf). The evaluation module pins the file digest. |

```sh
python code/main.py --models MODEL_DIR
```

The original live generation used Vulkan1 on an RTX 4050 laptop GPU. Pick a device with the llama-server --list-devices command, omit the flag for automatic selection or use --device none for CPU inference. On Linux use bin/llama-server. The runner starts two authenticated loopback servers with four inference slots each. Six workers share these servers. Both models use temperature zero and seed 42. Hardware, kernels and batching can change the selected sentence, usage and hashes. Use a separate extraction for experiments because the run replaces the traces and reports.

## Semantic and counterfactual evaluation

For the submitted run, the default command rechecks independent Microsoft Phi-4-mini-instruct responses from `evaluation/semantic.jsonl`. A separate prompt requests a semantic classification for each serialized plan. The reviewer sees a condensed evidence summary, signed conditions and the actual proposed actions. It cannot verify media on its own. The response is keyed to the full request, plan, retrieved records, ranking, rules and prompt. The model was run through the local server with four slots, temperature zero and seed 723. The independent screening is additional to the programmatic checks and 30 earlier development notes. The screened labels and the control results are reported before any independent adjudication. An absent, failed or mismatched review yields NOT_EVALUATED. FAIL, unresolved WARN and missing coverage block release. A separate written adjudication in findings.json must reference the exact event to resolve a model flag. Adjudication never clears a hard failure.

To refresh just the screening, run `python code/evaluation/semantic.py --models MODEL_DIR`, then `python code/evaluation/main.py`. Collection resumes missing reviews. Use a new extraction for changing model pins, prompts or production output. The same model processes 12 deliberately damaged copies separately, recorded in judge_controls.jsonl. Controls do not contribute to any case verdict. The prompts and model ledgers are supplied for reproducibility. The raw controls measure whether the judge notices known errors. In this release the model raised one alert in twelve controls, with the wrong issue category. It missed eleven known errors. The earlier screen raised two alerts in twelve controls. The combined verdict depends on the independent guards and documented evidence review. It does not estimate end-to-end accuracy.

The matched experiment in ablation.md reruns the deterministic planner, reconstructs the model-assisted plan from the original calls, then checks paired text-only and video-observation calls for the disputed masters. To repeat the paired calls use `python code/evaluation/ablation.py --models MODEL_DIR`. The two orderings measure sensitivity to position. Original media was inspected during development. Frame observations in footage.py use master hashes and absolute times, so two served cuts of the same file have different evidence. Other assets still depend on the catalog annotations.

Independent SQL checks and a second marginal-dollar audit are summarized in critical_audit.md. Calibration is isolated after scored plans and traces are written. Samples, judgment labels, control outputs and the targeted audit notes are never supplied as planning evidence. A runtime test blocks access to these files during deterministic planning. On replay the two generation responses are checked against the exact prompts. Full-run usage is separate from additional local evaluation in the same report.

## Agent

The API is `strategy.plan(archive, request)`. Instantiate `evidence.Archive(dataset_path)` once per batch. Pass one row of the request CSV as a dictionary. The result is a pair containing the structured plan and its audit trace. Requests are independent. Money and outcomes never carry across requests.

* **Retrieval.** Eight read-only SQLite databases are indexed in memory. A case selects scopes and deliveries. The ad catalog identifies the actual creative. A named external delivery can supply benchmark evidence only. Campaign IDs select briefs and the requested outcome takes precedence over intermediate events. Snapshots must be published by the cutoff. Spend clearances must be both published and effective. The latest applicable snapshot replaces earlier totals. An operational dashboard cannot displace a required signed reconciliation.
* **Measurement.** Combine disjoint blocks of the same assigned arm and scope by summing counts, spending and review denominators. Exclude unlinked refill audiences and report them separately. Unknown counts remain null. A measured zero has no defined cost per outcome. Compare review fractions before rounding. Pending risk blocks rollout except when a request explicitly authorizes a worst-case bound. For that exception, report the range and leave the observed value pending.
* **Allocation.** Rank the marginal outcomes per dollar or incremental contribution per dollar. Each dollar consumes its ad allowance, shared scope allowance and applicable overall ceiling. These ceilings are nested for this release. Moving a feasible dollar from a lower yield to a higher yield improves the objective, so the sorted fill is optimal under constant historical yields. Positive fulfillment limits conservatively cap predicted volume at the observed rate. Signed block alternatives use integer cents and floor the projected outcome count. Net projections deduct the specified incentive per order and the full reservation price. The fixed two-market menu is enumerated with the account and any local constraints. Test costs never change rollout funds.
* **Creative evidence.** The annotations in creative.py were developed with OpenAI Codex by inspecting original frames, images, captions and CTAs. The release includes shared masters and multi-line gallery paths. Every file is checked against assets.json. A changed asset needs a fresh review. Cues are keyed by creative and matched to the current requirement. No scored case IDs or decisions appear in the planner. Asset times use the master video clock. Engagement suggests experiments, while qualifying results and signed eligibility determine rollout.
* **Comparisons.** experiments.py compares actual payloads, button labels and copy languages against audience settings and the assignment record. It separates changed destinations and combined creative edits from isolated contrasts. A proposed comparison varies one attribute and retains the required audience, placement and offer. Priced trials compare total costs, capacity and dates against the post-rollout balance. Reporting starts after full delivery days.
* **Follow-up decisions.** The optimizer proposes the current booking. The Qwen strategist selects one of two admissible actions for what to do next. Examples include a threshold for pausing spend and the minimum result count needed to beat the incumbent. The Liquid AI reviewer receives the verified summary, both alternatives in reverse order and the recommendation. It accepts or replaces that recommendation by generating an allowed sentence under a grammar. This is a constrained editorial decision. Both models can influence the follow-up, and neither can change bookings, source IDs, rates or prices. A malformed response stops the run. Prompts, grammar construction and model pins are in council.py. local_models.py manages the inference processes and returns the server token counts.
* **Language.** language.py and strategy.py express verified campaign results. Models at runtime work on text and reviewed creative descriptions. The original multimedia inspection took place during development. New types of contracts and new assets require review.

## Evaluation and limitations

The evaluator reads each case from the serialized CSV and runs hard checks first. Any failed check produces a FAIL and stops release. It independently parses the current signed prices, setup costs, delivery pace, inventory and requested result date. It reconciles the calculation with the test decision rule and written balance, verifies scope IDs in narrative text, and checks benchmarks, forecasts, upper bounds and attribution. A booking deadline alone never creates a test deadline.

The negative controls in `evaluation/mutations.py` corrupt independent copies of real cases, keeping trace totals synchronized to exercise the underlying guards. The report names each mutation and the specific reason for rejection. The original cases and CSV are unchanged.

`evaluation/flag_review.md` records a separate qualitative recheck of 30 named cases by OpenAI Codex during development. The evaluator binds each note in `evaluation/reviewed.json` to its request and base plan using a fingerprint. The planner never reads these notes. A changed decision or an open finding produces WARN and blocks release, even if the arithmetic passed. The separately validated follow-up sentence can vary on fresh inference. No qualitative note can override failed checks.

The report lists each delivery date beside the cutoff, the actual functions called, ad and scope IDs, media verification and per-model changes. Eligible but unfunded ads appear with their results. Rejected options may fail a limit while the chosen plan passes. The trace preserves each original model response and identifies cache replay.

The 37 worked examples check allocation maps and balances, 270 decision metrics and worked comparison statuses and prices. They are used for tests only. evaluation/main.py independently joins the source tables with SQL, validates citations and publication dates, reconstructs the count and spend calculations, and solves an integer budget problem by dynamic programming. It separately checks indivisible and overlapping offers. All release budgets and actionable ceilings are in whole dollars. The secondary test uses unrounded ratios.

The evaluation also checks evidence IDs, experiment membership, contaminated cohorts, CTA confounding, language settings, time ranges, proposed changes, test costs and settlement dates. Its creative checks share the reviewed annotation vocabulary. They test consistency with those annotations and cannot independently establish whether a creative interpretation is persuasive. The verdicts measure local contract checks. They do not predict leaderboard scores or causal lift outside the observed audience.

The run writes `evaluation/traces.jsonl`, `evaluation/evaluation.md` and `evaluation/usage_report.md`. The reports include the CSV digest. The trace records retrieval IDs, selected evidence, inputs, gates, rankings, experiments, spend, balance and both model events. The evaluator checks the selected action and independently verifies stop, recovery, yield and break-even thresholds. Test doubles used for negative tests and forced disagreements are confined to tests. The CSV preserves the original input order and uses compact UTF-8 JSON with LF line endings.


## Corrective release

The [release comparison](evaluation/release_diff.md) lists every changed row, signed inputs behind the substantive differences, counterfactual results and caveats. The raw frozen screen, all 121 warning records and their adjudications remain in evaluation/historical. The current review has its own files. Neither ledger supplies planner evidence.

The production prompt includes the whole question. It binds the request, cutoff, deadline, restrictions, retrieved record contents and identities, account brief, peer candidates, approved creative identities, ranking, base plan, choices, model weights, role and prompt revision. The response digest covers the complete request body including generation settings. Response replay recomputes these inputs. Use new inference after any mismatch.

An ad is approved for the exact campaign, catalog ad, ordered set of relative asset IDs, copy, CTA, source and brand recorded in approved_assets.json. Each catalog path is the supplied asset identifier. Current bytes must match its SHA-256 on every inspection. New assets require review before use. The runtime cannot interpret new media automatically. The parser covers the supplied account language, explicit ad and scope restrictions and ISO dates. It is not a general natural-language contract interpreter. Database contents are a batch snapshot. Open a new Archive after source table updates.

The 500 active cases use new production events. The final execution uses prompt-verified replay. The development counterfactual ledger records the live baseline and changes to a sandbox fixture. The original fixture and model weights are outside the archive. The included corrective tests exercise equivalent edits on the supplied data without starting the models.

