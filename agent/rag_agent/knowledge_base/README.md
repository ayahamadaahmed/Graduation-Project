# MedMind knowledge base V3 (3.0-demo)

`_eval/` holds the synthetic evaluation sets (retrieval and safety); it is never indexed.

The single knowledge base: `agent/rag_agent/knowledge_base`. Markdown files are the only source; ingestion
derives passages, chunks, ids and the manifest from them.

```
kb.json                                    version, rules (path -> document_type), defaults
shared/                                    scope=global: every conversation may see it
  booking_and_platform.md ...              platform, reception, privacy guidance (V2, byte-identical)
  laboratory_faq.md                        how lab bookings, preparation questions and results are handled (V2)
  specialty_glossary.md, services/*.md     catalogue descriptions (V2)
  medical_education/                       NEW in V3 - general medical education (synthetic demo, needs medical review)
    lab_tests/<topic>.md                   what a test measures, why it is ordered, general preparation, about results
    conditions/<topic>.md                  anaemia, diabetes, high blood pressure, high cholesterol
    preparation/<topic>.md                 general blood-test and urine-sample preparation
    general/about_medical_information.md   what the assistant does and does not do; emergencies
    specialties/<specialty>.md             what 10 common specialties cover (aliases = the Booking Agent's specialty lexicon)
providers/<tenant_key>/profile.md          scope=tenant: only that provider's conversations (V2, byte-identical)
```

## Document format

```
# English title | العنوان بالعربي
<!-- scope=shared; tenant_key=shared; document_type=lab_test_info; source=...; topic=cbc; aliases=cbc, صورة دم, sorat dam;
     related_service=Complete Blood Count (CBC); review_status=demo_only; environment=graduation_demo; content_version=3.0-demo;
     updated_at=2026-12-18 -->

## Section heading (English)

### العربية (مصري)
...

### English
...
```

Rules (checked by `python -m rag_agent check`; ingestion refuses a knowledge base with errors):
- No patient data, names, national ids, phone numbers or e-mails.
- No prices, availability, slots or result-time promises in shared or medical documents: SQL/MCP are the only source.
- No medicine doses; no diagnosis; preparation is general and defers to the laboratory's confirmed instructions.
- Medical education is global only - never copied per provider. General content repeated in 3+ providers is an error.
- Every section in both Arabic (Egyptian) and English; `aliases` carry English, Arabic and Franco spellings.
- `review_status=demo_only` content is served only while `MEDMIND_KB_ALLOWED_REVIEW` includes it (graduation demo). A real deployment
  serves `reviewed` content only, after medical review.

The V2 `demo_reception_faq.md` files were not carried over: one template repeated for 16 providers, with fictional policies.
