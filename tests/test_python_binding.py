"""The interop wrapper must not report a settlement it did not perform."""

import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from python.basalt import BasaltClearinghouse, BasaltError, NettingResult


class BasaltBindingTest(unittest.TestCase):
    def test_native_operations_fail_if_library_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            wrapper = BasaltClearinghouse(str(Path(tmp) / "missing.so"))
            with self.assertRaisesRegex(BasaltError, "Native Basalt library unavailable"):
                wrapper.create_account("A", "BANKBIC")
            with self.assertRaisesRegex(BasaltError, "Native Basalt library unavailable"):
                wrapper.run_multilateral_netting()
            self.assertAlmostEqual(wrapper.calculate_span_margin([{"notional": 100, "haircut": 0.05}]), 5)

    def test_loading_error_is_preserved_without_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "libbasalt.so"
            path.touch()
            cause = OSError("invalid native library")
            with patch("python.basalt.ctypes.CDLL", side_effect=cause):
                wrapper = BasaltClearinghouse(str(path))
                with self.assertRaises(BasaltError) as raised:
                    wrapper.run_multilateral_netting()
                self.assertIs(raised.exception.__cause__, cause)

    def test_native_netting_error_is_not_a_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "libbasalt.so"
            path.touch()
            native = Mock()
            with patch("python.basalt.ctypes.CDLL", return_value=native):
                wrapper = BasaltClearinghouse(str(path))
                native.bslt_netting_run_cycle.return_value = 7
                with self.assertRaisesRegex(BasaltError, "status 7"):
                    wrapper.run_multilateral_netting()
                native.bslt_netting_run_cycle.return_value = 0
                self.assertEqual(wrapper.run_multilateral_netting(), NettingResult(0, 0, True))
