# CampaignIQ V2 pilot

[Readiness report](READINESS.md) · [Measured usage](results/usage_report.md) · [Machine-readable comparison](results/summary.json)

This directory is an isolated development copy. The scored release remains in the adjacent `hackerrank-orchestrate-december26-main` folder. Its historical evaluation files under `code/evaluation` belong to the earlier run. The new measurements are in `results`. There is no V2 scored CSV or replacement submission archive.

## Runtime

Use Python 3.11 or later with the standard library, the supplied `dataset` directory and the adjacent frozen checkout. The four local binaries or weights live in `../.campaign-llm` as described in the original [setup guide](code/README.md). The optional development bundle is an overlay. In a separate sibling directory, copy the verified release’s `code` and `dataset` folders first, then extract the pilot ZIP there. Allow its isolated local server wrapper to replace the copied one. Never extract over the original release. It excludes the dataset, credentials, weights, response caches and scored predictions. Run commands from this directory.

```powershell
python -B -m v2.test_v2
python -B code/test_corrective.py
python -B -m v2.guard_benchmark
python -B -m v2.report
```

The V2 tests include isolated transport doubles for failures and routing. They consume no real requests. The guard benchmark removes response signatures from the paired structured controls. The report checks original control hashes, event labels, local trace accounting and frozen file hashes. It reads the latest completed runs, preserving earlier run directories. Rebuilding the report does not call any model.

To repeat live local measurements with new inference, run the following. Choose a device available on your machine.

```powershell
python -B -m v2.local --models ../.campaign-llm --device Vulkan1 --frozen ../hackerrank-orchestrate-december26-main
python -B -m v2.local_compare --models ../.campaign-llm --device Vulkan1
python -B -m v2.report
```

The first command measures the original Phi reviewer and local two-model policy on fresh SQL cohorts. It blocks scored answer files once the evaluation controls are prepared. The second runs new Qwen and Liquid AI calls on the control set and role probes. Both create timestamped directories. The local server logs are diagnostic files outside the distributable archive.

## Optional free-only live benchmark

`Run-Free-Benchmark.cmd` starts the optional Windows benchmark. Use a user-level `OPENROUTER_API_KEY` or the private file `%USERPROFILE%\.config\campaigniq\openrouter.key`. If neither is configured, the launcher requests hidden input for this run only. The loader also recognizes a single local OpenRouter credential in a Windows text file with an extra .txt suffix or a local .env file. Keep credentials outside the checkout when possible. Never include them in chat, logs, archives or command arguments. No paid route is enabled. The CLI equivalent for a configured key is below.

```powershell
python -B -m v2.benchmark --live --max-calls 40
python -B -m v2.report
```

The benchmark transmits the selected control text, anonymized synthetic challenges and role tasks to OpenRouter. Some records include campaign names, placement requirements, textual creative observations and financial evidence. The control labels and target tool names remain local. The runtime sends no raw media. The five evidence functions have no model-provided arguments, use the active request scope and cutoff, and cannot execute arbitrary SQL or access arbitrary paths.

The shared SQLite ledger and account state must remain local. The research bundle contains redacted diagnostic outputs without an active quota database. Run any continuation in the original pilot workspace.

Only exact IDs in `v2/router.py` with current zero prices and text capability may be requested. The client uses fixed HTTPS endpoints without redirects or fallback providers. Model changes and unknown prices fail closed. Every completion attempt reserves capacity before sending. The SQLite counter at `results/.quota.sqlite` is shared across all roles, retries, threads and commands in this workspace. Keep that file for the full UTC day. The pilot caps attempts at 40 per day and spaces calls by at least 3.25 seconds. If the account reports remaining free requests, the client leaves two in reserve. External activity or another installation may reduce availability. HTTP 429 stops new dispatch across workers. Resuming requires positive account headroom after the shared cooldown, at least two minutes and any longer server hint. A billing anomaly blocks calls for the UTC day. The CLI has no automatic retry. The client can retry one 502, 503 or 504 on explicit configuration, counting it separately. The public catalog and credential-status lookups are outside completion quotas. See [OpenRouter limits](https://openrouter.ai/docs/api/reference/limits) and [routing controls](https://openrouter.ai/docs/guides/routing/provider-selection).

For the observed catalog, the intended screening cost is five ScaleDown decisions plus six four-record screens and three role probes for each of three text candidates. This totals 32 attempts before failures or quota exhaustion. The balance can support a limited paired ablation only if an independent reviewer and another specialist qualify. Unavailable roles are skipped. The pilot records individual remote coverage, partial evaluations, fallback decisions, and the actual resolved model. A separate recovery command, `python -B -m v2.resume --live`, uses the same quota ledger. It requests up to 4,096 output tokens for missing groups and uses a combined role probe for each responsive model. The first-pass protocol has a 768-token ceiling when supported. A wall-clock timer now bounds keep-alive responses, following an earlier 209-second incomplete Flint response. The recovery script reads only the current workspace’s original run, and must not be used to circumvent a provider limit or replace valid classifications. No automatic retries of failed user actions occur. Any paired trial with unqualified roles is isolated and marked exploratory. The paired pilot uses a shared scope cap and, when there is room for a second pair, a full-hold case. The recovery command retires a repeatedly throttled route for the run, uses low effort only where supported, and disables optional reasoning on Nemotron. It does not impose an unsupported setting on Flint. Reviewers passing qualification retain exclusive review authority in the optional runtime. The final fictional follow-up can be run once with `python -B -m v2.transfer --live` when two qualified role candidates and enough quota are available. It uses no source records. Additional errors revoke provisional role assignments. The JSON schema mode depends on advertised capabilities. Every response is validated locally. Model-generated tool arguments must be exactly an empty object.

## One-request API

Use an input JSON object with the columns from `marketing_requests.csv`, preserving all fields as strings and including the entire question. The case must have source scopes in the chosen dataset. No previous model traces are needed for a fresh plan.

```powershell
python -B -m v2.run --request request.json --mode deterministic
python -B -m v2.run --request request.json --mode local --device Vulkan1
python -B -m v2.run --request request.json --mode hybrid --allow-remote --max-calls 3
```

The additional `specialist` mode uses qualified remote roles without local language models. Explicit remote opt-in is required. Results are written to a new `results/plan-*` directory. New request handling has no response cache. The existing original replay logic remains available in the V1 code. Production decisions use current evidence, complete requests, approved asset hashes, dates, versioned prompts and current constraints. An unapproved asset binding stops retrieval, while a lack of eligible lines produces a justified hold.

For simple cases the specialist route uses deterministic calculations only. The hybrid route uses local follow-up models. Explicit restrictions, pending outcomes, fixed quotes, experiments, visual approvals and held spending trigger conditional investigation. The evidence model can select a read-only tool. The instruction and experiment roles flag disagreements. The strategist can propose only a verified action. A separate reviewer can veto that action. No response can change a booking, balance, metric or evidence citation. Disagreements require review. The log separates the original local trace from final accepted advice and binds the final row by digest.

The supplied implementation included Qwen, Liquid AI and Phi. A Gemini implementation was not found. `v2.adapters.GeminiBridge` accepts a caller-supplied Google generateContent transport explicitly confirmed as free. It is never invoked by default and has no implicit billing authority.

## Development record

The original main checkout holds the single append-only challenge log. V2 transcript exports are separate from the frozen archives. The active-session export is provisional. Run `Finish-Transcript.cmd` here after closing the conversation to capture the final reply. This pilot does not upload, replace or promote a challenge submission.

