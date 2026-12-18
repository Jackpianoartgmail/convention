import os
import subprocess
import threading
import tkinter as tk

BAT = r"C:\Users\Jack\Desktop\ActiveProjects\CaptionX\CAPTION_X\CX2\update.bat"
HERE = os.path.dirname(os.path.abspath(__file__))
LAST_FILE = os.path.join(HERE, "_update_commit.txt")

CREATE_NO_WINDOW = 0x08000000  # runs the bat with no terminal popup

RED, GREEN, AMBER = "#c0392b", "#1e7d34", "#9a7b00"

def load_last():
    try:
        with open(LAST_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""

def save_last(msg):
    try:
        with open(LAST_FILE, "w", encoding="utf-8") as f:
            f.write(msg)
    except OSError:
        pass

def git_text(directory, *args):
    """Read local Git metadata without showing a console or prompting."""
    try:
        result = subprocess.run(
            ["git", "-C", directory, *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def current_revision(directory):
    return git_text(directory, "rev-parse", "--verify", "HEAD")


def commit_summary(directory, before, after):
    """The newest imported commit subject, or None if none can be determined."""
    if not after or before == after:
        return None
    revision = before + ".." + after if before else after
    subject = git_text(directory, "log", "-1", "--format=%s", revision)
    return subject.splitlines()[0] if subject else None


class UpdateButton(tk.Tk):
    def __init__(self):
        super().__init__()
        self.overrideredirect(True)          # borderless
        self.attributes("-topmost", True)    # delete this line if it gets in the way
        self.geometry("360x36+200+120")
        self.configure(bg=RED)

        self._busy = False
        self._moved = False

        self._last_text = load_last()
        if not self._last_text:
            directory = os.path.dirname(BAT)
            self._last_text = commit_summary(directory, None, current_revision(directory)) or ""
            if self._last_text:
                save_last(self._last_text)
        self.label = tk.Label(
            self,
            text=self._last_text or "UPDATE",
            bg=GREEN if self._last_text else RED,
            fg="white",
            font=("Consolas", 10, "bold"),
        )
        self.label.pack(fill="both", expand=True)
        self.fit_label()

        self.label.bind("<ButtonPress-1>", self.on_press)
        self.label.bind("<B1-Motion>", self.on_drag)
        self.label.bind("<ButtonRelease-1>", self.on_release)
        self.label.bind("<Button-3>", lambda e: self.destroy())   # right-click = close
        self.bind("<Escape>", lambda e: self.destroy())           # Esc = close

    # --- drag vs click ---
    def on_press(self, e):
        self._px, self._py = e.x, e.y
        self._moved = False

    def on_drag(self, e):
        dx, dy = e.x - self._px, e.y - self._py
        if abs(dx) + abs(dy) > 4:
            self._moved = True
        self.geometry(f"+{self.winfo_x() + dx}+{self.winfo_y() + dy}")

    def on_release(self, e):
        if not self._moved:      # only fires on a real click, never after a drag
            self.run_update()

    # --- update ---
    def run_update(self):
        if self._busy:
            return
        self._busy = True
        self.label.config(bg=AMBER, text="UPDATING...")
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        ok, msg = False, ""
        directory = os.path.dirname(BAT)
        before = current_revision(directory)
        summary = None
        git_available = False
        try:
            p = subprocess.run(
                ["cmd", "/c", BAT],
                cwd=directory,
                stdin=subprocess.DEVNULL,      # so the bat's "pause" can't hang it
                capture_output=True, text=True,
                creationflags=CREATE_NO_WINDOW,
                timeout=180,
            )
            for line in (p.stdout or "").splitlines():
                line = line.strip()
                if line.lower().startswith("updating to "):
                    msg = line[12:].strip()
            if msg.startswith("origin/"):
                msg = msg[7:]
            ok = (p.returncode == 0) and bool(msg)
            if ok:
                after = current_revision(directory)
                summary = commit_summary(directory, before, after)
                git_available = bool(after) and (before == after or bool(summary))
        except Exception as ex:
            msg = str(ex)
        self.after(0, self._done, ok, msg, summary, git_available)

    def _done(self, ok, msg, summary, git_available):
        self._busy = False
        if ok and summary:
            self._last_text = summary
            save_last(summary)
        # A failed or no-change update never replaces the last description.
        text = self._last_text or ("UPDATE" if ok and git_available else "COMMIT INFO UNAVAILABLE" if ok else "FAILED - click to retry")
        self.label.config(bg=GREEN if ok and git_available else AMBER if ok else RED, text=text)
        self.fit_label()

    def fit_label(self):
        # Keep the whole one-line description visible when it fits the screen.
        self.update_idletasks()
        width = min(max(360, self.label.winfo_reqwidth() + 16), max(360, self.winfo_screenwidth() - 20))
        self.geometry(f"{width}x36")

if __name__ == "__main__":
    print("Update button running. Close this console to kill it (or right-click / Esc the button).")
    UpdateButton().mainloop()