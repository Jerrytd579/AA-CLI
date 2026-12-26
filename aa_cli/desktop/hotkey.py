"""Windows-wide F8 stop without reserving the key for other applications."""
import ctypes
import os
import threading


class StopKey:
    def __init__(self, stop):
        self.finish = threading.Event()
        self.ready = threading.Event()
        self.active = False
        self.thread = None
        if os.name == "nt":
            self.thread = threading.Thread(target=self._run, args=(stop,), daemon=True)
            self.thread.start()
            self.ready.wait(2)

    def _run(self, stop):
        user = ctypes.WinDLL("user32", use_last_error=True)
        try:
            user.GetAsyncKeyState.argtypes = [ctypes.c_int]
            user.GetAsyncKeyState.restype = ctypes.c_short
            user.GetAsyncKeyState(0x77)  # Discard taps from before this session.
            self.active = True
            self.ready.set()
            held = False
            while not self.finish.wait(.015):
                state = user.GetAsyncKeyState(0x77)
                pressed = bool(state & 0x8000)
                # A short tap can begin and end between two polls.
                if (pressed or state & 1) and not held:
                    stop()
                held = pressed
        finally:
            self.ready.set()

    def close(self):
        self.finish.set()
        if self.thread:
            self.thread.join()
