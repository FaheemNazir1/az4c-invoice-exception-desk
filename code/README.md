# Invoice exception desk (UC1, Part A)

Takes one supplier invoice, checks it against the purchase order, goods receipt, price agreements and the AP
policy, decides **pay / hold / escalate**, and records the decision in the mock ERP.

## Set up on a fresh Windows laptop

1. Install Python 3.12 from python.org and tick **Add python.exe to PATH**.
2. Install Git for Windows.
3. In PowerShell, from the repository folder:

```powershell
cd code
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env     # then open .env and paste your Groq and Gemini keys
```

If `import ssl` fails with "Access is denied", check whether your antivirus is blocking `libssl-3.dll`.

## Run

From `code/`:

```powershell
$env:DATA_DIR=".."
.\.venv\Scripts\python.exe -m app run --case ../samples/UC1-S01.json --out out/UC1-S01.json
.\.venv\Scripts\python.exe -m app eval --cases tests/cases     # writes tests/score.json
.\.venv\Scripts\python.exe -m app eval --cases ../samples
.\.venv\Scripts\python.exe -m unittest discover -s tests       # offline, no keys needed
```

`DATA_DIR` defaults to the repository root. `--auto-approve` releases a payment that needs approval.
Ten cases take a few minutes, because calls are spaced to stay inside the free rate limits.

**Outputs:** the result JSON (`--out`), `../mock_system/erp_payment_status.jsonl`,
`../mock_system/outbox/<invoice_id>.md` for holds, and `logs/calls.jsonl`.

## Design

Diagram: [docs/architecture.md](docs/architecture.md). Rules and their sources: [docs/rules_found.md](docs/rules_found.md).

1. **Triage** (Python): does the PO exist, is there a goods receipt, vendor status, recent bank change, another
   invoice with the same total, a vendor email.
2. **Orchestrator plan** (model): picks the specialists.
3. **Safety net** (Python): adds any check the policy does not allow us to skip, and logs it.
4. **Specialists** (model + tools): each interprets its own tool results.
5. **Policy** (Python): priority order (AP-POL §7.1) and approval rule (§8).
6. **Orchestrator review** (model): may call one more specialist, then writes the reason.

| Specialist | Runs when | Tools it gets facts from |
|---|---|---|
| price_matcher | PO exists | `get_invoice`, `check_prices`, `get_price_agreements` |
| receipt_checker | PO and GRN exist | `check_quantities`, `get_grn_lines` |
| tax_checker | always | `check_gst` |
| vendor_risk | blocked vendor, risky bank change or same-total invoice | `get_vendor`, `check_bank_change`, `search_duplicates` |
| email_reader | vendor sent an email | `read_vendor_email`, `check_prices`, `search_duplicates` |

### What the models decide, and what they do not

The models choose which specialists to call, explain the findings, judge what a vendor email claims and write the
reason. **They do not decide pay, hold or escalate.** A checking specialist's answer is rejected unless its issue
codes and failing lines equal what Python computed.

This is deliberate: the policy is exact, money is involved, and vendor emails are untrusted. The cost is that
routing freedom is narrow (the safety net defines a minimum), and that **the eval score measures the Python rules,
not the models**: with no API keys at all, the ten cases still score 100.

Tools are plain functions called by the specialist's code, not model "function calling". The models never touch
the database or files.

## Models and why

| Role | Model | Why |
|---|---|---|
| Orchestrator | `gemini-3.5-flash-lite` (Gemini) | Larger Flash models timed out on the free tier when tested on 16 Dec 2026 |
| Specialists | `openai/gpt-oss-120b` (Groq), low reasoning effort | Fast, reliable JSON |

**Free-tier limit to know about:** on the key used here, Groq allows 10 requests a minute and **100 a day per
model**, which is roughly 30 invoices. After that, specialists fall back to the tool results (decisions are
unaffected). For a second daily allowance, set `GROQ_MODEL=openai/gpt-oss-20b` in `.env`.

Two providers, so their rate limits are separate and each can stand in for the other. Change a model with
`GROQ_MODEL` or `GEMINI_MODEL` in `.env`.

## Failure handling

| Problem | What happens |
|---|---|
| Answer does not fit the schema or disagrees with the tools | Retried up to 2 times with the error shown, then the Python tool result is used |
| 429, 5xx or timeout (30 s limit for a whole call) | Tried once on the other provider, then the Python tool result is used |
| Rate limits generally | Calls to each provider are spaced (Groq 6.5 s, Gemini 4.5 s) |
| Orchestrator skips a required check | Added by the safety net and logged |
| No GRN or unknown PO | Recorded as such; nothing is guessed (AP-POL §6.3) |
| Missing invoice or unreadable database | The run stops with an error and writes nothing |

Every model call is logged to `logs/calls.jsonl` with agent, model, prompt, response, tokens, latency, retries
and errors. `trace_id` in the result finds that run's lines.

## Security

Vendor email text is passed to one agent only, marked as data. It cannot change the decision, because the decision
is computed from database checks. If an email contains instructions (found by the model **or** a text pattern),
code adds to the reason that they were not followed. Emails to vendors are built from tool numbers only.

## Saved records

`mock_system/` is at the repository root, as `COMMON.md` says. Statuses: `released`, `on_hold`, `escalated`, and
`awaiting_approval` for a payment over ₹5 lakh without `--auto-approve`. Part A does not pause for a person.

## Tests and score

`tests/cases/` holds the 5 samples and 5 of mine, chosen for branches the samples miss: unknown PO, duplicate,
price variance with an injected email, bank change risk, and a clean invoice over ₹5 lakh. Expected answers were
written from the policy before the system was run. Score: see `tests/score.json`.

`tests/test_paths.py` forces the paths a normal run rarely hits: safety net, extra specialist call, retry,
provider switch, and the injected email.

## Known limits

- In live runs the safety net has not fired and an extra specialist call is rare (one in the last evaluation);
  `tests/test_paths.py` exercises both.
- Re-running a case appends another line to the mock ERP.
- Goods already billed on an earlier invoice against the same PO are not subtracted from the received quantity.
- Price agreements are read from the current table layout of the agreement documents.
