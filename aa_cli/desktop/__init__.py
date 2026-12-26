"""Translate between the Windows desktop and the image the macro reads.

windows locates the player, dock fits it inside the GUI and viewport maps
points between coordinate systems. driver checks the window before sending
input. hotkey lets a stop request reach the worker even outside the GUI.
"""
