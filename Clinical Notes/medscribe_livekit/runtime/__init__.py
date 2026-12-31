"""The Clinical Notes agent's LiveKit runtime: what MedMind plugs into the tested engine (``medscribe_livekit.engine``).

Nothing here imports the MedMind Backend or any database library: the Backend hands in SQL-backed ports (consent source, grant lookup, transcript sink,
session source). That keeps this package testable on its own and the Backend in charge of authentication, authorization and persistence.
"""
