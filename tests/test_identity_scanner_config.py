import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import identity


class IdentityScannerConfigTests(unittest.TestCase):
    def test_identity_scanner_uses_existing_suggester_venv_override(self):
        configured = r"C:\app\venv\Scripts\python.exe"
        with patch.dict(os.environ, {"CAPTIONX_SUGGESTER_PYTHON": configured}):
            scanner = identity.InsightFaceScanner()
            self.assertEqual(scanner._python_path(), configured)

    def test_explicit_python_path_takes_precedence(self):
        configured = r"D:\custom\python.exe"
        scanner = identity.InsightFaceScanner(python=configured)
        self.assertEqual(scanner._python_path(), configured)

    def test_scanner_uses_persistent_worker_protocol(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "fake_worker.py"
            worker.write_text(
                "import json,sys\n"
                "print(json.dumps({'ready': True}), flush=True)\n"
                "for line in sys.stdin:\n"
                " req=json.loads(line)\n"
                " print(json.dumps({'embeddings': [[1.0, 0.0]]}), flush=True)\n",
                encoding="utf-8",
            )
            scanner = identity.InsightFaceScanner(python=sys.executable, worker=worker)
            try:
                self.assertEqual(scanner.embeddings("sample.jpg"), [[1.0, 0.0]])
                self.assertEqual(scanner.embeddings("second.jpg"), [[1.0, 0.0]])
            finally:
                scanner.close()


if __name__ == "__main__":
    unittest.main()
