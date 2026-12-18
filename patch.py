import ast
import re
import shutil
import subprocess
import sys
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import scrolledtext

EXT_PATH = Path(__file__).resolve().parent / "extensions.py"
BAK_PATH = Path(__file__).resolve().parent / "extensions.py.bak"

PATCH_HEADER_RE = re.compile(r"^#\s*===\s*PATCH:\s*([A-Za-z0-9_\-]+)\s*===\s*$", re.MULTILINE)


def list_installed_patches(content: str) -> list[str]:
    return PATCH_HEADER_RE.findall(content)


def ensure_base_imports(content: str) -> str:
    additions = []
    if not re.search(r"^\s*import\s+copy\b", content, re.MULTILINE):
        additions.append("import copy")
    if not re.search(r"^\s*import\s+trees\b", content, re.MULTILINE):
        additions.append("import trees")
    if additions:
        return "\n".join(additions) + "\n\n" + content
    return content


def inject_snippet(raw_snippet: str) -> tuple[bool, str]:
    snippet = raw_snippet.strip()
    if not snippet:
        return False, "Error: Snippet is empty."

    # 1. Validate Python syntax of the snippet
    try:
        ast.parse(snippet)
    except SyntaxError as e:
        err = (
            f"SyntaxError in snippet (line {e.lineno}, col {e.offset}): {e.msg}\n"
            f"Line: {(e.text or '').strip()}"
        )
        return False, err

    # 2. Extract or assign patch ID
    m = PATCH_HEADER_RE.search(snippet)
    patch_id = m.group(1) if m else "custom_patch"
    start_tag = f"# === PATCH: {patch_id} ==="
    end_tag = f"# === END PATCH: {patch_id} ==="

    lines = [
        ln for ln in snippet.splitlines()
        if not ln.strip().startswith("# === PATCH:") and not ln.strip().startswith("# === END PATCH:")
    ]
    block = f"{start_tag}\n" + "\n".join(lines) + f"\n{end_tag}\n"

    if not EXT_PATH.exists():
        EXT_PATH.write_text("import copy\nimport trees\n\n", encoding="utf-8")

    orig_content = EXT_PATH.read_text(encoding="utf-8")
    shutil.copyfile(EXT_PATH, BAK_PATH)

    base_content = ensure_base_imports(orig_content)

    # 3. Replace existing patch block if present, otherwise append
    pattern = re.compile(
        rf"^\#\s*===\s*PATCH:\s*{re.escape(patch_id)}\s*===.*?^\#\s*===\s*END PATCH:\s*{re.escape(patch_id)}\s*===\n?",
        re.MULTILINE | re.DOTALL,
    )
    if pattern.search(base_content):
        new_content = pattern.sub(block, base_content)
        action = f"Updated existing patch '{patch_id}'"
    else:
        sep = "\n" if base_content.endswith("\n") else "\n\n"
        new_content = base_content + sep + block
        action = f"Injected new patch '{patch_id}'"

    # 4. Validate combined file syntax & test-import with trees
    try:
        ast.parse(new_content)
        EXT_PATH.write_text(new_content, encoding="utf-8")
        res = subprocess.run(
            [sys.executable, "-c", "import trees, extensions"],
            cwd=str(EXT_PATH.parent),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0:
            shutil.copyfile(BAK_PATH, EXT_PATH)
            return (
                False,
                f"Runtime import check failed (reverted to backup):\n\n"
                f"STDOUT:\n{res.stdout.strip()}\n\nSTDERR:\n{res.stderr.strip()}",
            )
    except Exception:
        shutil.copyfile(BAK_PATH, EXT_PATH)
        return False, f"Failed (reverted to backup):\n{traceback.format_exc()}"

    return True, f"SUCCESS: {action} into {EXT_PATH.name}! (Restart app.py to load changes)"


def remove_patch(patch_id: str) -> tuple[bool, str]:
    if not EXT_PATH.exists():
        return False, "Error: extensions.py not found."
    orig = EXT_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"\n*^\#\s*===\s*PATCH:\s*{re.escape(patch_id)}\s*===.*?^\#\s*===\s*END PATCH:\s*{re.escape(patch_id)}\s*===\n?",
        re.MULTILINE | re.DOTALL,
    )
    if not pattern.search(orig):
        return False, f"Error: Patch '{patch_id}' not found."
    shutil.copyfile(EXT_PATH, BAK_PATH)
    EXT_PATH.write_text(pattern.sub("\n", orig), encoding="utf-8")
    return True, f"Removed patch '{patch_id}'."


class PatchHelperApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("CaptionX — extensions.py Snippet Injector")
        root.geometry("920x680")
        root.configure(bg="#111318")

        # Upper pane: editor + installed patches list
        top = tk.Frame(root, bg="#111318")
        top.pack(fill=tk.BOTH, expand=True, padx=12, pady=(12, 6))

        left = tk.Frame(top, bg="#111318")
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        tk.Label(
            left, text="Paste Snippet Below (Ctrl+Enter to Inject):",
            bg="#111318", fg="#e5e7eb", font=("Segoe UI", 10, "bold")
        ).pack(anchor="w", pady=(0, 6))

        self.editor = scrolledtext.ScrolledText(
            left, bg="#181b22", fg="#e5e7eb", insertbackground="#e5e7eb",
            font=("Consolas", 10), relief=tk.FLAT, undo=True, height=18
        )
        self.editor.pack(fill=tk.BOTH, expand=True)
        self.editor.bind("<Control-Return>", lambda e: self.on_inject())

        right = tk.Frame(top, bg="#111318", width=220)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=(12, 0))
        right.pack_propagate(False)

        tk.Label(
            right, text="Installed Patches:",
            bg="#111318", fg="#9ca3af", font=("Segoe UI", 9, "bold")
        ).pack(anchor="w", pady=(0, 6))

        self.patch_list = tk.Listbox(
            right, bg="#181b22", fg="#60a5fa", font=("Consolas", 9),
            relief=tk.FLAT, highlightthickness=0
        )
        self.patch_list.pack(fill=tk.BOTH, expand=True)

        tk.Button(
            right, text="Remove Selected Patch", command=self.on_remove,
            bg="#262b36", fg="#fca5a5", relief=tk.FLAT, pady=5
        ).pack(fill=tk.X, pady=(6, 0))

        # Action bar
        bar = tk.Frame(root, bg="#111318")
        bar.pack(fill=tk.X, padx=12, pady=6)

        tk.Label(
            bar, text="Output / Error Log (selectable & printed to console):",
            bg="#111318", fg="#9ca3af", font=("Segoe UI", 9, "bold")
        ).pack(side=tk.LEFT)

        tk.Button(
            bar, text="Copy Log", command=self.copy_log,
            bg="#262b36", fg="#e5e7eb", relief=tk.FLAT, padx=12, pady=5
        ).pack(side=tk.RIGHT, padx=(6, 0))

        tk.Button(
            bar, text="Clear Editor", command=lambda: self.editor.delete("1.0", tk.END),
            bg="#262b36", fg="#e5e7eb", relief=tk.FLAT, padx=12, pady=5
        ).pack(side=tk.RIGHT, padx=(6, 0))

        tk.Button(
            bar, text="Inject into extensions.py", command=self.on_inject,
            bg="#2563eb", fg="#ffffff", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, padx=16, pady=5
        ).pack(side=tk.RIGHT)

        # Selectable Output / Error Log console box
        self.log_box = scrolledtext.ScrolledText(
            root, bg="#0d0f14", fg="#d1d5db", insertbackground="#e5e7eb",
            font=("Consolas", 9), relief=tk.FLAT, height=9
        )
        self.log_box.pack(fill=tk.X, padx=12, pady=(0, 12))
        self.write_log(f"Ready. Target file: {EXT_PATH}", ok=True)

        self.refresh_list()

    def write_log(self, msg: str, ok: bool = True):
        # Always print to terminal console as well
        stream = sys.stdout if ok else sys.stderr
        print(f"\n--- PatchHelper ---\n{msg}\n-------------------", file=stream, flush=True)

        self.log_box.delete("1.0", tk.END)
        self.log_box.insert(tk.END, msg)
        self.log_box.config(fg="#34d399" if ok else "#f87171")

    def copy_log(self):
        text = self.log_box.get("1.0", tk.END).strip()
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()

    def refresh_list(self):
        self.patch_list.delete(0, tk.END)
        if EXT_PATH.exists():
            for p in list_installed_patches(EXT_PATH.read_text(encoding="utf-8")):
                self.patch_list.insert(tk.END, p)

    def on_inject(self):
        ok, msg = inject_snippet(self.editor.get("1.0", tk.END))
        self.write_log(msg, ok=ok)
        self.refresh_list()

    def on_remove(self):
        sel = self.patch_list.curselection()
        if not sel:
            return
        pid = self.patch_list.get(sel[0])
        ok, msg = remove_patch(pid)
        self.write_log(msg, ok=ok)
        self.refresh_list()


if __name__ == "__main__":
    root = tk.Tk()
    PatchHelperApp(root)
    root.mainloop()