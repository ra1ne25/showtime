"""A visible caret passes preparation only with the user's recorded decision."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_preparation import _caret_exception


class CaretExceptionTests(unittest.TestCase):
    def test_complete_record_is_accepted(self):
        self.assertTrue(_caret_exception({"source": "chat", "reference": "r", "quote": "Да, оставляем курсор"}))

    def test_missing_or_blank_fields_are_rejected(self):
        for value in (None, True, {}, {"source": "chat", "reference": "r"},
                      {"source": "chat", "reference": "r", "quote": "  "}):
            self.assertFalse(_caret_exception(value))


if __name__ == "__main__":
    unittest.main()
