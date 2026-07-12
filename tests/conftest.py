import os

# License side effects must never touch the real ~/.kubecraft during tests.
os.environ.setdefault("HOME", "/tmp/kubecraft-test-home")
os.makedirs("/tmp/kubecraft-test-home", exist_ok=True)
