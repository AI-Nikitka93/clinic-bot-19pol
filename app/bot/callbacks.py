from typing import Optional
from datetime import date
from aiogram.filters.callback_data import CallbackData

class TalonListCB(CallbackData, prefix="t"):
    a: str                   # Action: 'n' (next), 'p' (prev), 'c' (current)
    o: int                   # Offset (e.g., 0, 10, 20)
    l: int                   # Limit (e.g., 10)
    d: Optional[int] = None  # Date filter in YYMMDD integer format (e.g., 260719)
    doc: Optional[int] = None # Doctor ID
    spec: Optional[int] = None # Specialty ID (for viewspec_all equivalent)

    @classmethod
    def encode_date(cls, filter_date: date) -> int:
        """Helper to convert date to compact int: 2026-07-19 -> 260719"""
        return int(filter_date.strftime("%y%m%d"))
        
    def decode_date(self) -> Optional[date]:
        """Helper to convert compact int back to date"""
        if not self.d:
            return None
        # Pad with zeros in case of early months/days e.g. 090101 -> 90101
        s = str(self.d).zfill(6) 
        return date(int("20" + s[:2]), int(s[2:4]), int(s[4:6]))
