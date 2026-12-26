"""Run one match with a single owner for the mouse and keyboard.

session starts the worker. live.Run owns the match state shared by observation,
positioning and placement. Each confirmed placement adds a tower that direct
can revisit for upgrades and commander can use for a support rotation.
"""
