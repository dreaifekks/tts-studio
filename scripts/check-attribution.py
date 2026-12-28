"""Check incoming commits for clean human Git authorship and trailers."""

import re
import subprocess
import sys

ASSISTANT_RE = re.compile(
    r"(?:Claude(?: Code| (?:Opus|Sonnet|Haiku)(?: [0-9.]+)?)?"
    r"|(?:OpenAI )?Codex(?: CLI)?|(?:Google )?Gemini(?: CLI| Code Assist)?"
    r"|(?:Google )?Antigravity)(?:\[bot\])?",
    re.IGNORECASE,
)


def check(base: str, tip: str) -> int:
    fmt = "%h%x00%an%x00%cn%x00%(trailers:key=Co-authored-by,valueonly,unfold,separator=%x00)"
    log = subprocess.check_output(
        ["git", "log", "--format=" + fmt, "--end-of-options", f"{base}..{tip}", "--"],
        text=True,
    )
    rejected = False
    count = 0
    for line in log.splitlines():
        if not line:
            continue
        count += 1
        sha, author, committer, *trailers = line.split("\0")
        for field, names in (
            ("author", [author]),
            ("committer", [committer]),
            ("Co-authored-by", trailers),
        ):
            for name in names:
                if name and ASSISTANT_RE.search(name):
                    print(f"[attribution] {sha}: prohibited {field}: {name}", file=sys.stderr)
                    rejected = True
    if rejected:
        return 1
    print(f"check-attribution: OK ({count} commits checked in {base}..{tip})")
    return 0


if __name__ == "__main__":
    base_arg = sys.argv[1] if len(sys.argv) > 1 else "origin/master"
    tip_arg = sys.argv[2] if len(sys.argv) > 2 else "HEAD"
    sys.exit(check(base_arg, tip_arg))
