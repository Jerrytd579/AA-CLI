"""Watch F7 and F8 for both interfaces without reserving the keys."""

import ctypes
import os
import threading


def press(state, held):
    """Recognize a new key down or a short tap between two Windows polls."""
    # The high bit reports the current position. The low bit can report
    # a press and release that both happened since the previous poll.
    return bool(state & 0x8001) and not held


class StopKey:
    """Watch F7 and F8 independently of the game worker so a wait or slow read can be interrupted."""

    def __init__(self, stop, pause=None):
        """Give Windows a moment to start polling and leave the listener inactive on other
        systems.
        """
        self.finish = threading.Event()
        self.ready = threading.Event()
        self.active = False
        self.thread = None
        if os.name == "nt":
            self.thread = threading.Thread(target=self._run, args=(stop, pause), daemon=True)
            self.thread.start()
            self.ready.wait(2)

    def _run(self, stop, pause):
        """Call stop on the first poll of a press, then wait for a release before repeating."""
        user = ctypes.WinDLL("user32", use_last_error=True)
        try:
            user.GetAsyncKeyState.argtypes = [ctypes.c_int]
            user.GetAsyncKeyState.restype = ctypes.c_short
            # Discard taps from before the app started. Process F8 first.
            keys = {0x77: stop, 0x76: pause}
            held = {key: bool(user.GetAsyncKeyState(key) & 0x8000) for key in keys}
            self.active = True
            self.ready.set()
            while not self.finish.wait(0.015):
                for key, callback in keys.items():
                    state = user.GetAsyncKeyState(key)
                    if callback and press(state, held[key]) and (key == 0x77 or not held[0x77]):
                        callback()
                    held[key] = bool(state & 0x8000)
        finally:
            self.ready.set()

    def close(self):
        """Signal the polling thread to exit and wait for it to finish."""
        self.finish.set()
        if self.thread:
            self.thread.join()
