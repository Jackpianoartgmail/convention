"""Install the newest version while the app reboots.

Only updates that build on the installed version are applied, local edits are
never thrown away, and a version that cannot start is rolled back.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPOSITORY = "https://github.com/Jackpianoartgmail/convention.git"
LOG = "_reboot_log.txt"


def _git(directory, *args, timeout=30):
    """Return (succeeded, output or error text). Never prompts or raises."""
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
            creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    return result.returncode == 0, (result.stdout if result.returncode == 0 else result.stderr).strip()


def installed_version(directory=HERE):
    """The title and time of the commit the app is running, or None without Git."""
    ok, text = _git(directory, "log", "-1", "--format=%ct%n%s")
    if not ok or "\n" not in text:
        return None
    timestamp, subject = text.split("\n", 1)
    return {"subject": subject, "timestamp": int(timestamp)}


def starts(directory):
    """Whether the code in this folder can still be loaded by Python."""
    try:
        return subprocess.run(
            [sys.executable, "-B", "-c", "import app"], cwd=str(directory), stdin=subprocess.DEVNULL,
            capture_output=True, timeout=90,
            creationflags=0x08000000 if os.name == "nt" else 0).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _builds_on(directory, older, newer):
    return _git(directory, "merge-base", "--is-ancestor", older, newer)[0]


def update(directory=HERE, check=starts):
    """Move to the newest safe version, note the outcome in a log and describe it."""
    before = _git(directory, "rev-parse", "--short", "HEAD")[1]
    result = _update(directory, check)
    after = _git(directory, "rev-parse", "--short", "HEAD")[1]
    try:
        with open(Path(directory) / LOG, "a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {before} -> {after} "
                      f"{result['status']}: {' '.join(result['message'].split())}\n")
    except OSError:
        pass
    return result


def _update(directory, check):
    ok, old = _git(directory, "rev-parse", "--verify", "HEAD")
    if not ok:
        return {"status": "unavailable", "message": "Not updated: this folder is not a Git copy."}
    remotes = _git(directory, "remote")[1].split()
    source = ("origin" if "origin" in remotes else remotes[0]) if remotes else REPOSITORY
    for attempt in range(2):  # A single dropped connection should not skip the update.
        ok, error = _git(directory, "fetch", "--prune", source, "+refs/heads/*:refs/update-source/*", timeout=60)
        if ok:
            break
        time.sleep(2 if attempt == 0 else 0)
    if not ok:
        return {"status": "failed", "message": "Not updated: GitHub could not be reached. " + error[-200:]}
    ok, listing = _git(directory, "for-each-ref", "--sort=-committerdate",
                       "--format=%(committerdate:unix) %(objectname) %(refname)", "refs/update-source")
    tips = [line.split(" ", 2) for line in listing.splitlines()] if ok else []
    target = next((revision for _, revision, _ in tips
                   if revision != old and _builds_on(directory, old, revision)), None)
    if not target:
        current = int(_git(directory, "show", "-s", "--format=%ct", old)[1] or 0)
        for when, revision, ref in tips:
            if int(when) > current and not _builds_on(directory, revision, old):
                branch = ref.removeprefix("refs/update-source/")
                return {"status": "failed", "message":
                        f"Not installed: the newer change on {branch} does not build on your version."}
        return {"status": "current", "message": "Already up to date."}
    ok, error = _git(directory, "merge", "--ff-only", "--quiet", target)
    if not ok:
        return {"status": "failed", "message": "Not updated: files changed on this PC are in the way. " + error[:300]}
    if not check(directory):
        _git(directory, "reset", "--keep", old)
        return {"status": "failed", "message": "The new update would not start, so your previous version was kept."}
    return {"status": "updated", "message": "Updated just now."}
