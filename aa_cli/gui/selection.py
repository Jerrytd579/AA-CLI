"""Optional visual calibration on a scaled copy of a saved frame."""

from PIL import Image


def select_box(frame, title):
    """Return a user-drawn rectangle in original screenshot pixels for calibration."""
    try:
        import tkinter as tk

        from PIL import ImageTk

        root = tk.Tk()
    except (ImportError, RuntimeError) as exc:
        raise ValueError(
            "Visual selection needs Python with Tk. Pixel coordinates can also be supplied."
        ) from exc
    except Exception as exc:
        raise ValueError(f"Cannot open selection window: {exc}") from exc
    try:
        root.title(title)
        preview = frame.copy()
        preview.thumbnail(
            (max(100, root.winfo_screenwidth() - 100), max(100, root.winfo_screenheight() - 180)),
            Image.Resampling.LANCZOS,
        )
        img = ImageTk.PhotoImage(preview, master=root)
        tk.Label(root, text=title + "   |   Drag a rectangle. Esc cancels.").pack()
        canvas = tk.Canvas(
            root, width=preview.width, height=preview.height, highlightthickness=0, cursor="crosshair"
        )
        canvas.pack()
        canvas.create_image(0, 0, anchor="nw", image=img)
        start = []
        result = []

        def begin(event):
            """Remember the first corner and clear the previous outline."""
            start[:] = [event.x, event.y]
            canvas.delete("selection")

        def move(event):
            """Redraw the selection preview as the pointer moves."""
            if start:
                canvas.delete("selection")
                canvas.create_rectangle(
                    *start, event.x, event.y, outline="#ff3560", width=2, tags="selection"
                )

        def end(event):
            """Finish the selection and allow the modal window to return."""
            if start:
                xs = sorted(
                    max(0, min(frame.width, round(x * frame.width / preview.width)))
                    for x in (start[0], event.x)
                )
                ys = sorted(
                    max(0, min(frame.height, round(y * frame.height / preview.height)))
                    for y in (start[1], event.y)
                )
                if xs[1] - xs[0] >= 8 and ys[1] - ys[0] >= 8:
                    result.extend((xs[0], ys[0], xs[1], ys[1]))
                    root.quit()

        canvas.bind("<ButtonPress-1>", begin)
        canvas.bind("<B1-Motion>", move)
        canvas.bind("<ButtonRelease-1>", end)
        root.bind("<Escape>", lambda _: root.quit())
        root.protocol("WM_DELETE_WINDOW", root.quit)
        root.mainloop()
        if not result:
            raise ValueError("Selection cancelled")
        return tuple(result)
    finally:
        root.destroy()
