"""
The Global (discovery) scope of the ONE MedMind engine: one patient conversation across every verified provider (discovery, choice,
the handover to a provider's booking agent, and cancel / reschedule from the Global chat). Folder 07B-2 moved it out of
app/api/routers/global_ai.py (now only the HTTP and authorization adapter); Folder 07C-2 moved it from medmind.global_engine into the
engine, and its turn runs on the shared pipeline (medmind.engine.pipeline), stage by stage, like the Provider's turn.

Components (each one a package; nothing here imports them, so loading one part never loads the others):

    turn       one Global turn: the pipeline, its steps, the response and its refusals and degraded answers
    planning   what the message asks for: the planner (Qwen first, GPT fallback), plan validation and repair, search readiness
    session    what the conversation keeps: the search context, the pending question and the answers read by code
    search     the read-only public catalog through MCP: places, doctors, services, times, information answers
    choice     the numbered choices: places, doctors / services / branches, times
    replies    the patient-facing words: the reply model and its validation, and the server's own templates
    handoff    the handover to a provider's booking agent (tickets and links) and cancel / reschedule from here

The engine has no web framework dependency: it raises turn.outcomes.TurnRefused, and the router turns it into an HTTP answer.
"""
