"""Convenience launcher.  python main.py [dashboard|api|init-db|test|check-config|candidates|import-jobs|filter|drafts|batch-drafts|sync|followups|analytics]"""
import subprocess
import sys


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "dashboard"
    from cli import COMMANDS
    if cmd in COMMANDS:
        from cli import run
        return run(cmd, sys.argv[2:])
    if cmd == "init-db":
        from backend.database import init_db
        init_db()
        print("Database initialised.")
        return 0
    if cmd == "api":
        return subprocess.call([sys.executable, "-m", "uvicorn", "backend.api:app", "--reload"])
    if cmd == "test":
        return subprocess.call([sys.executable, "-m", "pytest", "--cov=.", "-q"])
    return subprocess.call([sys.executable, "-m", "streamlit", "run", "app.py"])


if __name__ == "__main__":
    raise SystemExit(main())
