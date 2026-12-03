# Fixture: B6 pass — model identifier read from an environment variable, not hardcoded
import os

MODEL_ID = os.environ.get("ZOGO_MODEL_ID", "")
