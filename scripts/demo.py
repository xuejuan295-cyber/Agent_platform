import os
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(args):
    return subprocess.Popen(args, cwd=ROOT, env=os.environ.copy())


def main():
    mock = run([sys.executable, "-m", "backend.mock_openai"])
    app = run([sys.executable, "-m", "backend.app"])

    def shutdown(_signum=None, _frame=None):
        mock.terminate()
        app.terminate()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        app.wait()
    finally:
        shutdown()
        mock.wait(timeout=5)


if __name__ == "__main__":
    main()
