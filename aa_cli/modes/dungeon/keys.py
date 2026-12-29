"""Free reward claims. Never use coins, event currency, gems or Robux."""

from aa_cli.config.fixed import normalized
from aa_cli.gameplay.idle import idle_jump
from aa_cli.vision.field import blackout
from aa_cli.vision.reading import read_key
from aa_cli.vision.signals import central_notice, confirmed_lobby, invitation
from aa_cli.vision.text import key


def claim(words):
    """Locate an unambiguous free key reward while excluding nearby purchase controls."""
    labels = [(key(w.text), w) for w in words if 0.08 < w.x < 0.92 and 0.08 < w.y < 0.94]
    names = {n for n, _ in labels}
    if not names.intersection({"dailyrewards", "dailylogin", "dailyquests", "quests", "dailyloginrewards"}):
        return None
    candidates = []
    for name, w in labels:
        if name not in {"claim", "collect", "free"}:
            continue
        row = [n for n, o in labels if abs(w.y - o.y) < 0.045 and abs(w.x - o.x) < 0.65]
        split_name = any(
            a == "dungeon"
            and b in {"key", "keys"}
            and 0 < right.x - left.x < 0.14
            and abs(right.y - left.y) < 0.018
            and abs(left.y - w.y) < 0.045
            and abs(left.x - w.x) < 0.65
            for a, left in labels
            for b, right in labels
        )
        if (split_name or any(n.startswith("dungeonkey") for n in row)) and not any(
            "buy" in n or "robux" in n or "purchase" in n or "gems" in n for n in row
        ):
            candidates.append((w.x, w.y))
    # Multiple separate free rows are safe to service top to bottom.
    # Withhold ambiguous controls on the same row.
    for point in sorted(candidates, key=lambda p: p[1]):
        if sum(abs(y - point[1]) < 0.06 for _, y in candidates) == 1:
            return point
    return None


def scan(run):
    """Check the visible quest pages and count successful claim inputs."""
    total = 0
    opened = False
    last = None
    while total < 10:
        frame = run.desktop.capture()
        if blackout(frame):
            raise ValueError("Wait for the lobby before collecting keys.")
        words = run.reader(frame)
        point = claim(words)
        if point and point != last:

            def same(f):
                """Require the same free reward after hovering over it."""
                other = claim(run.reader(f))
                return other and max(abs(a - b) for a, b in zip(point, other)) < 0.008

            if not run.desktop.confirmed_click(point, same):
                break
            # Wait through the claim animation. Count only a stable disappearance.
            clear = 0
            for _ in range(8):
                run.wait(0.32)
                fresh = run.desktop.capture()
                if blackout(fresh):
                    clear = 0
                    continue
                clear = 0 if same(fresh) else clear + 1
                if clear == 2:
                    break
            if clear < 2:
                run.note("Free key claim unchanged. No second click sent")
                break
            total += 1
            last = point
            continue
        if not opened and confirmed_lobby(frame, run.reader):

            def quests(f):
                """Verify the lobby and quest label together before opening the panel."""
                return (
                    confirmed_lobby(f, run.reader)
                    and read_key(run.reader, f, (740, 265, 795, 288), 0.62) == "quests"
                )

            if run.desktop.confirmed_click(normalized((765, 251)), quests):
                opened = True
                run.wait(0.8)
                continue
        break
    return total


def collect(run):
    """Report one pass or wait five minutes between passes when Repeat is requested."""
    from aa_cli.navigation.lobby import center_modal

    def clear_lobby(frame):
        """A quest, stage or purchase panel can leave both lobby buttons visible."""
        return (
            not blackout(frame)
            and not center_modal(frame)
            and not central_notice(frame)
            and not invitation(frame)
            and confirmed_lobby(frame, run.reader)
        )

    total = 0
    while True:
        total += scan(run)
        status = f"Free Dungeon Key claim buttons cleared: {total}"
        if run.mode != "repeat":
            run.task_complete = True
            return status
        run.note(status + " | checking again in five minutes")
        # Five minutes between scans is not permission to press Space.
        # Only a completely idle lobby can qualify after two full intervals.
        idle_jump(run, clear_lobby)
        run.wait(300)
