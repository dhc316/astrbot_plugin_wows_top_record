"""Python 3.10 compatibility helpers for unittest.IsolatedAsyncioTestCase."""

from __future__ import annotations

import unittest


class CompatAsyncTestCase(unittest.IsolatedAsyncioTestCase):
    """Polyfill TestCase.enterContext / enterClassContext (added in Python 3.11)."""

    if not hasattr(unittest.TestCase, "enterContext"):

        def enterContext(self, cm):  # noqa: N802
            result = cm.__enter__()
            self.addCleanup(cm.__exit__, None, None, None)
            return result

    if not hasattr(unittest.TestCase, "enterClassContext"):

        @classmethod
        def enterClassContext(cls, cm):  # noqa: N802
            result = cm.__enter__()
            cls.addClassCleanup(cm.__exit__, None, None, None)
            return result
