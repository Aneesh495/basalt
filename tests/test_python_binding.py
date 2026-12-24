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

    def test_account_fields_must_fit_the_native_byte_width(self):
        native = Mock()
        native.bslt_account_create.return_value = 0
        with patch("python.basalt.ctypes.CDLL", return_value=native):
            wrapper = BasaltClearinghouse("/unused/libbasalt.so")
            for field, value in (("account_id", "X" * 17), ("account_id", "\u00e9" * 9),
                                 ("owner_bic", "BANKCODEXXXX"), ("currency", "USDX")):
                with self.subTest(field=field, value=value):
                    kwargs = {"account_id": "X" * 16, "owner_bic": "BANKCODEXXX", "currency": "USD"}
                    kwargs[field] = value
                    with self.assertRaisesRegex(BasaltError, field + ".*bytes"):
                        wrapper.create_account(**kwargs)
            native.bslt_account_create.assert_not_called()
            self.assertTrue(wrapper.create_account("X" * 16, "BANKCODEXXX", "USD"))
            self.assertEqual(native.bslt_account_create.call_args.args[:3],
                             (b"X" * 16, b"BANKCODEXXX", b"USD"))

    def test_account_fields_reject_nul_before_native_string_truncation(self):
        native = Mock()
        with patch("python.basalt.ctypes.CDLL", return_value=native):
            wrapper = BasaltClearinghouse("/unused/libbasalt.so")
            for field, value in (("account_id", "A\0B"), ("owner_bic", "BANK\0BIC"),
                                 ("currency", "U\0D")):
                with self.subTest(field=field):
                    kwargs = {"account_id": "A", "owner_bic": "BANKBIC", "currency": "USD"}
                    kwargs[field] = value
                    with self.assertRaisesRegex(BasaltError, field + ".*NUL"):
                        wrapper.create_account(**kwargs)
            native.bslt_account_create.assert_not_called()

    def test_account_type_is_not_truncated_by_the_native_adapter(self):
        native = Mock()
        native.bslt_account_create.return_value = 0
        with patch("python.basalt.ctypes.CDLL", return_value=native):
            wrapper = BasaltClearinghouse("/unused/libbasalt.so")
            for value in (-1, 2**16, 2**32 + 1):
                with self.subTest(value=value):
                    with self.assertRaisesRegex(BasaltError, "account_type.*0..65535"):
                        wrapper.create_account("A", "BANKBIC", account_type=value)
            native.bslt_account_create.assert_not_called()
            self.assertTrue(wrapper.create_account("A", "BANKBIC", account_type=7))
            self.assertEqual(native.bslt_account_create.call_args.args[3].value, 7)

    def test_non_integer_values_fail_before_native_calls(self):
        native = Mock()
        with patch("python.basalt.ctypes.CDLL", return_value=native):
            wrapper = BasaltClearinghouse("/unused/libbasalt.so")
            for value in (1.25, True, "8"):
                with self.subTest(value=value):
                    with self.assertRaisesRegex(BasaltError, "account_type must be an integer"):
                        wrapper.create_account("A", "BANKBIC", account_type=value)
                    for field in ("num_nodes", "num_edges"):
                        with self.assertRaisesRegex(BasaltError, field + " must be an integer"):
                            wrapper.run_multilateral_netting(**{field: value})
            native.bslt_account_create.assert_not_called()
            native.bslt_netting_run_cycle.assert_not_called()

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

    def test_netting_dimensions_must_fit_native_unsigned_fields(self):
        native = Mock()
        native.bslt_netting_run_cycle.return_value = 0
        with patch("python.basalt.ctypes.CDLL", return_value=native):
            wrapper = BasaltClearinghouse("/unused/libbasalt.so")
            for field, value in (("num_nodes", -1), ("num_nodes", 2**16),
                                 ("num_edges", -1), ("num_edges", 2**32)):
                with self.subTest(field=field, value=value):
                    with self.assertRaisesRegex(BasaltError, field + ".*range"):
                        wrapper.run_multilateral_netting(**{field: value})
            native.bslt_netting_run_cycle.assert_not_called()
            wrapper.run_multilateral_netting(num_nodes=2**16 - 1, num_edges=2**32 - 1)
            self.assertEqual([x.value for x in native.bslt_netting_run_cycle.call_args.args[:2]],
                             [2**16 - 1, 2**32 - 1])


    def test_credit_limit_is_not_silently_discarded_by_adapter(self):
        native = Mock()
        native.bslt_account_create.return_value = 0
        with patch("python.basalt.ctypes.CDLL", return_value=native):
            wrapper = BasaltClearinghouse("/unused/libbasalt.so")
            for limit in (100, -1, float("nan"), float("inf"), True, "0"):
                with self.subTest(limit=limit):
                    with self.assertRaisesRegex(BasaltError, "credit_limit"):
                        wrapper.create_account("A", "BANKBIC", credit_limit=limit)
            native.bslt_account_create.assert_not_called()
            self.assertTrue(wrapper.create_account("A", "BANKBIC", credit_limit=0.0))
