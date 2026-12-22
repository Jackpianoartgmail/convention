import os
import unittest
from unittest.mock import patch

import identity


class IdentityScannerConfigTests(unittest.TestCase):
    def test_identity_scanner_uses_existing_suggester_venv_override(self):
        with patch.dict(os.environ, {"CAPTIONX_SUGGESTER_PYTHON": r"C:\\app\\venv\\Scripts\\python.exe"}):
            scanner = identity.InsightFaceScanner()
            self.assertEqual(scanner._python_path(), r"C:\\app\\venv\\Scripts\\python.exe")

    def test_explicit_python_path_takes_precedence(self):
        scanner = identity.InsightFaceScanner(python=r"D:\\custom\\python.exe")
        self.assertEqual(scanner._python_path(), r"D:\\custom\\python.exe")


if __name__ == "__main__":
    unittest.main()
