import os
import subprocess
import threading
import tkinter as tk

BAT = r"C:\Users\Jack\Desktop\ActiveProjects\CaptionX\CAPTION_X\CX2\update.bat"
# This repository moved. Keep using the old clone's configured origin as one
# candidate, and also fetch the current Convention GitHub repository.
CURRENT_REPOSITORY = "https://github.com/Jackpianoartgmail/convention.git"
CURRENT_REMOTE = "_current_convention"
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

def run_git(directory, *args, timeout=90):
    """Run a non-interactive git command for the updater."""
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "Never"
    try:
        return subprocess.run(
            ["git", "-C", directory, *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=timeout, env=env,
        )
    except (OSError, subprocess.SubprocessError) as ex:
        return None


def normalized_url(url):
    return url.rstrip("/").removesuffix(".git").lower() if url else ""


def update_directory():
    """Update the checkout containing this script; use the old path only as fallback."""
    root = git_text(HERE, "rev-parse", "--show-toplevel")
    if root:
        return root
    legacy = os.path.dirname(BAT)
    return git_text(legacy, "rev-parse", "--show-toplevel") or legacy


def ensure_remote(directory, name, url):
    existing = git_text(directory, "remote", "get-url", name)
    if existing is None:
        result = run_git(directory, "remote", "add", name, url)
    elif normalized_url(existing) != normalized_url(url):
        result = run_git(directory, "remote", "set-url", name, url)
    else:
        return True
    return bool(result and result.returncode == 0)


def update_refs(directory):
    """Fetch from the old project's configured origin and the current repository."""
    legacy_directory = os.path.dirname(BAT)
    target_origin = git_text(directory, "remote", "get-url", "origin")
    legacy_origin = git_text(legacy_directory, "remote", "get-url", "origin")

    # Reuse a target checkout's origin when present. If the legacy installation
    # still exists, also import its origin URL into this checkout under its own
    # remote name, rather than updating the legacy folder by mistake.
    remotes = []
    if target_origin:
        remotes.append(("origin", target_origin))
    if legacy_origin and normalized_url(legacy_origin) not in {
        normalized_url(target_origin), normalized_url(CURRENT_REPOSITORY)
    }:
        remotes.append(("_legacy_source", legacy_origin))
    if normalized_url(CURRENT_REPOSITORY) not in {
        normalized_url(url) for _, url in remotes
    }:
        remotes.append((CURRENT_REMOTE, CURRENT_REPOSITORY))
    if not remotes:
        remotes.append((CURRENT_REMOTE, CURRENT_REPOSITORY))

    for name, url in remotes:
        if not ensure_remote(directory, name, url):
            return False, f"Could not configure remote {name}"

    fetched = []
    errors = []
    for remote, _url in remotes:
        result = run_git(directory, "fetch", "--prune", remote)
        if result and result.returncode == 0:
            fetched.append(remote)
        else:
            detail = result.stderr.strip() if result else "git could not be started"
            errors.append(f"{remote}: {detail}")
    if not fetched:
        return False, "Could not fetch either repository. " + " | ".join(errors)

    refs_result = run_git(
        directory, "for-each-ref", "--format=%(refname) %(objectname)",
        *(f"refs/remotes/{remote}" for remote in fetched),
    )
    refs = []
    if refs_result and refs_result.returncode == 0:
        for line in refs_result.stdout.splitlines():
            parts = line.split()
            if len(parts) == 2 and not parts[0].endswith("/HEAD"):
                refs.append((parts[0], parts[1]))
    if not refs:
        return False, "Fetched repositories but found no remote branches"
    target = choose_update_target(directory, refs)
    if not target:
        return False, "Could not select a remote commit"
    ref, revision = target
    reset = run_git(directory, "reset", "--hard", revision)
    if not reset or reset.returncode:
        detail = reset.stderr.strip() if reset else "git could not be started"
        return False, "Reset failed: " + detail
    return True, ref


def choose_update_target(directory, refs):
    """Prefer a commit that contains the other remote's history; for divergent
    histories, fall back to newest committer timestamp, matching the old updater's
    newest-remote-branch policy.
    """
    unique = {}
    for ref, revision in refs:
        unique.setdefault(revision, ref)
    revisions = list(unique)
    maximal = []
    for candidate in revisions:
        is_ancestor = False
        for other in revisions:
            if candidate == other:
                continue
            result = run_git(directory, "merge-base", "--is-ancestor", candidate, other, timeout=20)
            if result and result.returncode == 0:
                is_ancestor = True
                break
        if not is_ancestor:
            maximal.append(candidate)
    if not maximal:
        maximal = revisions

    def commit_time(revision):
        result = run_git(directory, "show", "-s", "--format=%ct", revision, timeout=20)
        try:
            return int(result.stdout.strip()) if result and result.returncode == 0 else -1
        except ValueError:
            return -1

    chosen = max(maximal, key=commit_time)
    return unique[chosen], chosen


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
            directory = update_directory()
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
        try:
            directory = update_directory()
            before = current_revision(directory)
            ok, msg = update_refs(directory)
            after = current_revision(directory) if ok else None
            summary = (commit_summary(directory, before, after) or commit_summary(directory, None, after)) if ok else None
            git_available = bool(after) and (before == after or bool(summary))
        except Exception as ex:
            ok, msg, summary, git_available = False, str(ex), None, False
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