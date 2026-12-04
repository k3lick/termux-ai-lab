import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ScriptTests(unittest.TestCase):
    def test_bash_scripts_parse(self):
        bash = shutil.which("bash")
        self.assertIsNotNone(bash)
        for name in ("install.sh", "stop.sh"):
            r = subprocess.run([bash, "-n", str(ROOT / name)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr or r.stdout}")

    def test_powershell_scripts_parse(self):
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if not pwsh:
            self.skipTest("PowerShell not installed in this environment")
        for name in ("install.ps1", "stop.ps1"):
            # Tokenize parses without executing
            cmd = (
                f"$errors=$null; [void][System.Management.Automation.PSParser]::Tokenize("
                f"(Get-Content -Raw '{ROOT / name}'), [ref]$errors); "
                f"if($errors.Count -gt 0){{ $errors | Format-List * | Out-String | Write-Error; exit 1 }}"
            )
            r = subprocess.run([pwsh, "-NoProfile", "-Command", cmd], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr or r.stdout}")


if __name__ == "__main__":
    unittest.main()
