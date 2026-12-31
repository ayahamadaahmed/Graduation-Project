"""The Medical Information Agent: ``agent`` (answer pipeline), ``answer`` (grounded writing and
its checks), ``safety`` (dose / own-result / diagnosis boundaries; emergencies stay with ``medmind.safety.guard``), ``models`` (Qwen ->
GPT through the shared gateway), ``router`` (deterministic routing), ``stages`` (the Booking Agent integration points), ``chat`` (the
per-process bridge) and ``runtime``."""
