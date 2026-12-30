"""
Run the tests from the project folder:

    python -m Tests          rules, tools, saving and protection (seconds)
    python -m Tests live     sample chats with the real Gemini (1-2 minutes)
"""

import sys
import unittest


if "live" in sys.argv[1:]:
    from Tests.live_chats import run

    sys.exit(run())

tests = unittest.defaultTestLoader.discover("Tests", top_level_dir=".")
result = unittest.TextTestRunner(verbosity=1, buffer=True).run(tests)
print("\nALL TESTS PASSED" if result.wasSuccessful() else "\nSOME TESTS FAILED")
sys.exit(not result.wasSuccessful())
