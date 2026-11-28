"""Run the API and Vite development server under a single terminal command."""

import signal
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from time import sleep


def main() -> int:
    project = Path(__file__).resolve().parent.parent
    commands: list[tuple[Sequence[str], Path]] = [
        ([sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", "8000"], project),
        (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--strictPort"], project / "web"),
    ]
    processes: list[subprocess.Popen] = []

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        for command, cwd in commands:
            processes.append(subprocess.Popen(command, cwd=cwd, start_new_session=True))
        while all(process.poll() is None for process in processes):
            sleep(0.25)
        return next(process.returncode or 1 for process in processes if process.returncode is not None)
    except KeyboardInterrupt:
        return 0
    finally:
        for process in processes:
            if process.poll() is None:
                if sys.platform == "win32":
                    process.terminate()
                else:
                    import os

                    os.killpg(process.pid, signal.SIGTERM)
        for process in processes:
            process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
