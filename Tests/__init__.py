"""
Settings for the tests. They use an empty, temporary database and a test
password, so real students are never touched.
"""

import atexit
import os
import shutil
import tempfile

FOLDER = tempfile.mkdtemp(prefix="pac-ai-test-")
atexit.register(shutil.rmtree, FOLDER, ignore_errors=True)

os.environ["PAC_AI_DB"] = os.path.join(FOLDER, "students.db")
os.environ["COUNSELLOR_PASSWORD"] = "test-only-pass"

# Empty values also stop the real ones in .env from being used
for name in (
    "GEMINI_API_KEY", "PAC_AI_LIVE", "ALLOWED_SITES", "CLIENT_IP_HEADER",
):
    os.environ[name] = ""
