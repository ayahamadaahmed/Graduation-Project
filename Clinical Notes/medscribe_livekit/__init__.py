"""medscribe_livekit: the Clinical Notes agent's real-time LiveKit participation (online consultations).

``engine``   the LiveKit consultation engine, PORTED from the tested consultation_poc (M3-M4): consent gate with watermark/epoch, participant
             directory, LiveKit intake (subscribe-only, consent-gated), speech-to-text bridge, utterance assembly, attribution, evidence ledger,
             commit pipeline, live wiring. Behaviour is unchanged; only the import of the PoC's component loader was removed (medscribe is
             importable directly here). See PORTING.md for the file-by-file provenance.
``runtime``  the new integration code: ports to MedMind (consent source, grant lookup, transcript sink), the per-consultation agent, the supervisor,
             the speech-to-text provider factory.
``testing``  stand-ins for MedMind's identity world, used ONLY by the ported tests. Never imported by runtime code.
No runtime code imports consultation_poc, and none needs it to exist.
"""
