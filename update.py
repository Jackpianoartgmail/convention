import os
import subprocess
import threading
import tkinter as tk

# Legacy installation path is retained only to discover its configured remote.
# Updates are applied to the checkout containing this script.
BAT = r"C:\Users\Jack\Desktop\ActiveProjects\CaptionX\CAPTION_X\CX2\update.bat"
CURRENT_REPOSITORY = "https://github.com/Jackpianoartgmail/convention.git"
HERE = os.path.dirname(os.path.abspath(__file__))
LAST_FILE = os.path.join(HERE, "_update_commit.txt")
CREATE_NO_WINDOW = 0x08000000

RED, GREEN, AMBER = "#c0392b", "#1e7d34", "#9a7b00"


def git_text(directory, *args):
    try:
        result = subprocess.run(
            ["git", "-C", directory, *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def run_git(directory, *args, timeout=120):
    try:
        return subprocess.run(
            ["git", "-C", directory, *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as ex:
        return None


def run_git_url(*args, timeout=60):
    try:
        return subprocess.run(
            ["git", *args], stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def current_revision(directory):
    return git_text(directory, "rev-parse", "--verify", "HEAD")


def commit_summary(directory, revision):
    if not revision:
        return None
    subject = git_text(directory, "log", "-1", "--format=%s", revision)
    return subject.splitlines()[0] if subject else None


def update_directory():
    """Resolve the checkout containing update.py; use legacy folder as fallback."""
    root = git_text(HERE, "rev-parse", "--show-toplevel")
    if root:
        return root
    legacy = os.path.dirname(BAT)
    return git_text(legacy, "rev-parse", "--show-toplevel") or legacy


def normalized_url(url):
    return url.rstrip("/").removesuffix(".git").lower() if url else ""


def _short_remote_name(url):
    value = url.rstrip("/").removesuffix(".git")
    return value.rsplit("/", 1)[-1].rsplit(":", 1)[-1]


def _source_error(url, detail):
    text = f"{detail} (source: {url})"
    if "repository not found" in detail.lower() or "authentication failed" in detail.lower():
        text += ". GitHub reports this when a repository is missing or inaccessible. If this is the private source, authenticate this PC's Git client with an account that can access it; Arena authentication is separate."
    return text


def discover_sources(directory):
    """Build dropdown choices from configured remotes plus the current repo."""
    sources = []
    seen = set()

    def add(label, url):
        key = normalized_url(url)
        if key and key not in seen:
            seen.add(key)
            sources.append({"label": label, "url": url})

    names = git_text(directory, "remote") or ""
    for name in names.splitlines():
        url = git_text(directory, "remote", "get-url", name)
        if url:
            add(f"{name} — {_short_remote_name(url)}", url)

    legacy_directory = os.path.dirname(BAT)
    if os.path.isdir(legacy_directory):
        legacy_url = git_text(legacy_directory, "remote", "get-url", "origin")
        if legacy_url:
            add(f"Legacy origin — {_short_remote_name(legacy_url)}", legacy_url)

    add(f"Convention — {_short_remote_name(CURRENT_REPOSITORY)}", CURRENT_REPOSITORY)
    return sources


def pull_selected_source(directory, url):
    """Fetch only the selected GitHub URL and reset to its default branch tip."""
    if not url:
        return False, "Choose a GitHub source from the arrow menu"

    head = run_git_url("ls-remote", "--symref", url, "HEAD")
    if not head or head.returncode:
        detail = head.stderr.strip() if head else "git could not be started"
        return False, f"Could not contact GitHub: {_source_error(url, detail)}"

    fetch = run_git(
        directory, "fetch", "--prune", url,
        "+refs/heads/*:refs/update-source/*",
    )
    if not fetch or fetch.returncode:
        detail = fetch.stderr.strip() if fetch else "git could not be started"
        return False, f"Fetch failed: {_source_error(url, detail)}"

    refs = run_git(
        directory, "for-each-ref", "--format=%(refname) %(objectname)",
        "refs/update-source",
    )
    branches = []
    if refs and refs.returncode == 0:
        for line in refs.stdout.splitlines():
            parts = line.split()
            if len(parts) == 2:
                ref, revision = parts
                timestamp = git_text(directory, "show", "-s", "--format=%ct", revision)
                try:
                    branches.append((int(timestamp), ref, revision))
                except (TypeError, ValueError):
                    continue
    if not branches:
        return False, "Fetched the selected source but found no branch tips"

    # Preserve the old updater's behavior: use the branch with the newest
    # commit timestamp, not necessarily GitHub's default branch. This matters
    # when the actively maintained branch is ahead of main.
    _timestamp, branch, target = max(branches)
    reset = run_git(directory, "reset", "--hard", target)
    if not reset or reset.returncode:
        detail = reset.stderr.strip() if reset else "git could not be started"
        return False, f"Reset failed: {detail}"
    return True, branch


class UpdateButton(tk.Tk):
    def __init__(self):
        super().__init__()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry("380x36+200+120")
        self.configure(bg=RED)
        self._busy = False
        self._moved = False
        self.directory = update_directory()
        self.sources = discover_sources(self.directory)
        self.selected_source = self.sources[0] if self.sources else None
        self._last_text = commit_summary(self.directory, current_revision(self.directory)) or ""

        self.label = tk.Label(
            self, text=self._last_text or "UPDATE", bg=GREEN if self._last_text else RED,
            fg="white", font=("Consolas", 10, "bold"), anchor="w", padx=8,
        )
        self.label.pack(side="left", fill="both", expand=True)

        self.source_menu = tk.Menu(self, tearoff=0)
        self.source_button = tk.Button(
            self, text="▼", command=self.show_source_menu,
            bg=GREEN if self._last_text else RED, fg="white",
            activebackground=AMBER, activeforeground="white",
            relief="flat", borderwidth=0, font=("Consolas", 10, "bold"), padx=9,
        )
        self.source_button.pack(side="right", fill="y")
        self._source_var = tk.StringVar(value=self.selected_source["label"] if self.selected_source else "No source")
        for source in self.sources:
            self.source_menu.add_radiobutton(
                label=source["label"], variable=self._source_var,
                value=source["label"], command=lambda item=source: self.select_source(item),
            )
        if not self.sources:
            self.source_menu.add_command(label="No GitHub sources found", state="disabled")

        self.fit_label()
        self.label.bind("<ButtonPress-1>", self.on_press)
        self.label.bind("<B1-Motion>", self.on_drag)
        self.label.bind("<ButtonRelease-1>", self.on_release)
        self.label.bind("<Button-3>", lambda e: self.destroy())
        self.bind("<Escape>", lambda e: self.destroy())

    def show_source_menu(self):
        """Post the menu explicitly; this is reliable for the borderless window."""
        if not self.sources:
            return
        x = self.source_button.winfo_rootx()
        y = self.source_button.winfo_rooty() + self.source_button.winfo_height()
        try:
            self.source_menu.tk_popup(x, y)
        finally:
            self.source_menu.grab_release()

    def select_source(self, source):
        self.selected_source = source
        self._source_var.set(source["label"])
        self.label.config(text=f"SOURCE: {source['label']}")
        self.fit_label()

    def on_press(self, e):
        self._px, self._py = e.x, e.y
        self._moved = False

    def on_drag(self, e):
        dx, dy = e.x - self._px, e.y - self._py
        if abs(dx) + abs(dy) > 4:
            self._moved = True
        self.geometry(f"+{self.winfo_x() + dx}+{self.winfo_y() + dy}")

    def on_release(self, e):
        if not self._moved:
            self.run_update()

    def run_update(self):
        if self._busy:
            return
        if not self.selected_source:
            self.label.config(bg=RED, text="NO GITHUB SOURCE")
            return
        self._busy = True
        self.label.config(bg=AMBER, text=f"PULLING {self.selected_source['label']}...")
        threading.Thread(target=self._worker, args=(self.selected_source,), daemon=True).start()

    def _worker(self, source):
        try:
            ok, result = pull_selected_source(self.directory, source["url"])
            after = current_revision(self.directory) if ok else None
            summary = commit_summary(self.directory, after) if ok else None
            if ok and not summary:
                summary = "Already up to date"
            git_available = bool(after)
        except Exception as ex:
            ok, result, summary, git_available = False, str(ex), None, False
        self.after(0, self._done, ok, result, summary, git_available, source)

    def _done(self, ok, result, summary, git_available, source):
        self._busy = False
        if ok:
            self._last_text = summary or "UPDATE COMPLETE"
            try:
                with open(LAST_FILE, "w", encoding="utf-8") as f:
                    f.write(self._last_text)
            except OSError:
                pass
            text = self._last_text
        else:
            text = f"FAILED — {result}"
        color = GREEN if ok and git_available else RED if not ok else AMBER
        self.label.config(bg=color, text=text)
        self.source_button.config(bg=color)
        self.fit_label()

    def fit_label(self):
        self.update_idletasks()
        width = min(max(380, self.label.winfo_reqwidth() + 52), max(380, self.winfo_screenwidth() - 20))
        self.geometry(f"{width}x36")


if __name__ == "__main__":
    print("Update button running. Close this console to kill it (or right-click / Esc the button).")
    UpdateButton().mainloop()