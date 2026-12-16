# Architecture

```mermaid
flowchart TD
    CASE[case.json: invoice_id] --> TRIAGE[Triage - Python]
    TRIAGE --> PLAN{{Orchestrator: plan<br/>Gemini}}
    PLAN --> NET[Safety net - Python]
    NET --> PM{{Price matcher}}
    NET --> RC{{Receipt checker}}
    NET --> TC{{Tax checker}}
    NET --> VR{{Vendor risk and duplicate}}
    NET --> ER{{Email reader}}
    PM & RC & TC & VR --> POLICY[Priority order and approval - Python]
    ER -.interpretation only.-> REVIEW
    POLICY --> REVIEW{{Orchestrator: review and reason<br/>Gemini}}
    REVIEW -->|one more specialist| POLICY
    REVIEW --> SAVE[mock_erp.py]
    SAVE --> ERP[(mock_system/<br/>ERP status, outbox)]
    SAVE --> RESULT[result.json]

    subgraph TOOLS[tools.py - all arithmetic]
      T1[check_prices]
      T2[check_quantities]
      T3[check_gst]
      T4[check_bank_change<br/>search_duplicates]
      T5[read_vendor_email]
    end
    PM --- T1
    RC --- T2
    TC --- T3
    VR --- T4
    ER --- T5

    subgraph DATA[DATA_DIR - read only]
      DB[(data/ap.sqlite)]
      AGR[docs/vendor_agreements]
      MAIL[docs/vendor_emails]
    end
    TOOLS --> DATA
```

Hexagons are model calls; rectangles are plain Python. All model calls go through `llm.py`
(validate, retry, switch provider, fall back, log to `logs/calls.jsonl`). The specialists run on Groq.
Only the specialists that apply to an invoice are run.
