import os
import tempfile

# Use a throw-away data folder so tests never touch the real database.
os.environ["FOREMAN_DATA"] = tempfile.mkdtemp(prefix="foreman-test-")
os.environ.pop("FOREMAN_AGENT_CMD", None)
