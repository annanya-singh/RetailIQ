"""
Shared test configuration.
Ensures DB path is consistent and cleaned between test runs.
"""
import os
import sys

# Ensure project root is on path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# Set DB path to test location
os.environ["DB_PATH"] = os.path.join(PROJECT_ROOT, "data", "test_store.db")
