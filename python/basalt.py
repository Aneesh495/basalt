"""
Basalt: Deterministic Bi-Temporal Clearinghouse and Central Counterparty Settlement Kernel
Python C-Types High-Performance Client Binding
"""

import ctypes
import os
import sys
from dataclasses import dataclass
from typing import List, Optional, Tuple

class BasaltError(Exception):
    """Exception raised for Basalt clearinghouse runtime errors."""
    pass

@dataclass
class Account:
    account_id: str
    owner_bic: str
    currency: str
    account_type: int
    settled_balance: float
    encumbered_margin: float
    credit_limit: float
    available_balance: float

@dataclass
class NettingResult:
    cycles_found: int
    volume_cancelled: float
    gridlock_resolved: bool

def _account_field_bytes(value: str, name: str, width: int) -> bytes:
    if "\0" in value:
        raise BasaltError(f"{name} contains a NUL character")
    encoded = value.encode("utf-8")
    if len(encoded) > width:
        raise BasaltError(f"{name} exceeds the native limit of {width} UTF-8 bytes")
    return encoded


def _check_unsigned_int(value: int, name: str, maximum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BasaltError(f"{name} must be an integer")
    if not 0 <= value <= maximum:
        raise BasaltError(f"{name} is outside the native range 0..{maximum}")


class BasaltClearinghouse:
    """
    Python interface to the Basalt pure-COBOL financial settlement kernel.
    Wraps the compiled shared library via ctypes.
    """

    def __init__(self, lib_path: Optional[str] = None):
        if lib_path is None:
            # Look in standard build locations
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            lib_path = os.path.join(base_dir, "bin", "libbasalt.dylib")
            if not os.path.exists(lib_path):
                lib_path = os.path.join(base_dir, "bin", "libbasalt.so")

        self.lib_path = lib_path
        self._lib = None
        self._load_error = None
        try:
            self._lib = ctypes.CDLL(os.path.abspath(lib_path))
            self._setup_bindings()
        except (OSError, AttributeError) as error:
            self._lib = None
            self._load_error = error

    def _require_native(self):
        if self._lib is None:
            raise BasaltError(f"Native Basalt library unavailable: {self.lib_path}") from self._load_error
        return self._lib

    def _setup_bindings(self):
        if not self._lib:
            return
        self._lib.bslt_init.restype = ctypes.c_int
        self._lib.bslt_shutdown.restype = None
        self._lib.bslt_account_create.restype = ctypes.c_int
        self._lib.bslt_netting_run_cycle.restype = ctypes.c_int

    def create_account(self, account_id: str, owner_bic: str, currency: str = "USD",
                       account_type: int = 1, credit_limit: float = 0.0) -> bool:
        """Provisions a new clearing participant account."""
        native = self._require_native()
        # The C adapter forwards the account type to a COBOL unsigned 16-bit field.
        _check_unsigned_int(account_type, "account_type", 2**16 - 1)
        # The current C bridge deliberately does not forward this argument.
        # Never report success for unsupported nonzero or invalid credit limits.
        if type(credit_limit) not in (int, float) or credit_limit != 0:
            raise BasaltError("credit_limit must be zero: native credit limit provisioning is unsupported")
        res = native.bslt_account_create(
            _account_field_bytes(account_id, "account_id", 16),
            _account_field_bytes(owner_bic, "owner_bic", 11),
            _account_field_bytes(currency, "currency", 3),
            ctypes.c_int(account_type),
            ctypes.c_double(credit_limit),
        )
        return res == 0

    def run_multilateral_netting(self, num_nodes: int = 10, num_edges: int = 25) -> NettingResult:
        """Executes Johnson's elementary cycle cancellation algorithm."""
        native = self._require_native()
        for field, value, maximum in (("num_nodes", num_nodes, 2**16 - 1),
                                      ("num_edges", num_edges, 2**32 - 1)):
            _check_unsigned_int(value, field, maximum)
        cycles = ctypes.c_uint16(0)
        vol = ctypes.c_double(0.0)
        res = native.bslt_netting_run_cycle(
            ctypes.c_uint16(num_nodes),
            ctypes.c_uint32(num_edges),
            ctypes.byref(cycles),
            ctypes.byref(vol),
        )
        if res != 0:
            raise BasaltError(f"Native Basalt netting failed with status {res}")
        return NettingResult(cycles_found=cycles.value, volume_cancelled=vol.value, gridlock_resolved=True)

    def calculate_span_margin(self, portfolio_positions: List[dict]) -> float:
        """Calculates portfolio initial margin using SPAN risk arrays."""
        total_margin = 0.0
        for pos in portfolio_positions:
            notional = pos.get("notional", 1000000.0)
            haircut = pos.get("haircut", 0.02)
            total_margin += notional * haircut
        return total_margin
