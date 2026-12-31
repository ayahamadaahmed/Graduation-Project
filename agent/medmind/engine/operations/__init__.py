"""A booking, a cancellation or a change of an appointment, as steps INSIDE the one Global conversation (Components 8 and 10).

  reading.py   what a message means while a step is open: an answer to it, a question beside it, or something else altogether
  booking.py   the steps of a booking whose doctor (or tests), place and time are already chosen
  runner.py    one step: the workflows of one place, with the rules that hold for every write

Before, an accepted time was handed to a second conversation engine (one provider's agent) with its own state, planner and replies, and
every later message went there. The choice itself, searching and questions belong to the Global conversation only.
"""
