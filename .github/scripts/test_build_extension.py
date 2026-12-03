import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from build_extension import exported_symbols, verify_linux_symbols


class SymbolVisibilityTests(unittest.TestCase):
    @patch('build_extension.subprocess.check_output')
    def test_exports_ignore_elf_symbol_versions(self, output):
        output.return_value = (
            'GetSMExtAPI T 100 10\n'
            '_Znwm@@GLIBCXX_3.4 T 200 20\n'
            '_ZdlPv@GLIBCXX_3.4 W 300 30\n'
        )
        self.assertEqual(exported_symbols(Path('example.so')),
                         {'GetSMExtAPI', '_Znwm', '_ZdlPv'})

    def check_symbols(self, exports, arch='x86_64'):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp)
            runtime = package / 'libstdc++.so.6'
            runtime.touch()
            with patch('build_extension.subprocess.check_output', return_value=str(runtime)), \
                 patch('build_extension.exported_symbols', side_effect=[exports, {'_Znwm'}]):
                verify_linux_symbols('SourceScramble', package, arch)

    def test_clean_exports_pass(self):
        self.check_symbols({'GetSMExtAPI'})

    def test_runtime_exports_fail(self):
        with self.assertRaisesRegex(ValueError, 'exports libstdc\\+\\+ symbols: _Znwm'):
            self.check_symbols({'GetSMExtAPI', '_Znwm'})

    def test_missing_extension_entry_point_fails(self):
        with self.assertRaisesRegex(ValueError, 'Missing SourceMod entry point'):
            self.check_symbols(set())


if __name__ == '__main__':
    unittest.main()
