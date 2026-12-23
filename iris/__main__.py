"""CLI: python -m iris serve | python -m iris cmd "open notepad" | python -m iris brief"""
import json
import sys


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "serve":
        from .server import run_forever
        run_forever()
        return 0
    from .engine import Engine
    eng = Engine()
    if args[0] == "cmd":
        print(json.dumps(eng.handle(" ".join(args[1:])), indent=2, default=str))
    elif args[0] == "brief":
        print(json.dumps(eng.briefing(), indent=2))
    elif args[0] == "export-memory":
        print(eng.memory.export())
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
