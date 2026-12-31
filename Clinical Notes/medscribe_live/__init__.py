"""Live-model check for the Clinical Notes agent (run by a person, on purpose).

This package is the only place that can talk to a real model provider. It sends
SYNTHETIC consultations only, with credentials taken from ``CLINICAL_NOTES_*``
environment variables, and it never prints or stores a credential.

It measures what a real model does to the pipeline (latency, tokens, fallback,
how much of an answer the safety checks keep or withhold). It does not measure
clinical accuracy: that needs reference notes written and rated by clinicians.
"""