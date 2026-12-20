"""Try the language detector from the terminal.

    python -m scripts.detect "Mera account login nahi ho raha hai"
    python -m scripts.detect            (interactive; empty line to quit)
"""
import json
import sys

from app.services.language_detection import detect_language


def show(text: str) -> None:
    print(json.dumps(detect_language(text).as_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) > 1:
        show(" ".join(sys.argv[1:]))
    else:
        while (line := input("text> ").strip()):
            show(line)
