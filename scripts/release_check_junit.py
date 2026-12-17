"""Writes release_check.sh's results as JUnit XML, one test case per Python version and suite.

The Tests tab reads JUnit, so a release check started there reports which version and suite failed, with the end of
that suite's log as the reason, and no terminal is needed (testing profiles, 2026-12-17).

    python3 scripts/release_check_junit.py OUT.xml REPO VERSION:SUITE:STATUS:LOG [...]

STATUS is "ok" or "fail"; LOG is the suite's full log (kept outside the repository by release_check.sh).
"""
import re
import sys
from pathlib import Path
from typing import Iterable, Tuple
from xml.sax.saxutils import escape, quoteattr

TAIL_LINES = 60
# Characters XML 1.0 cannot carry, such as the escape codes of coloured output; one would make the whole file unreadable.
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _tail(log_path: str) -> str:
    try:
        lines = Path(log_path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return f"(log unreadable: {exc})"
    return _NOT_XML.sub("", "\n".join(lines[-TAIL_LINES:]))


def write_junit(out_path, repo: str, entries: Iterable[Tuple[str, str, str, str]]) -> None:
    """entries: (python version, suite, "ok" or "fail", log path)."""
    cases = []
    failures = 0
    for version, suite, status, log_path in entries:
        # No dot in the class name: a JUnit reader would take "py3.12" for a file path.
        attrs = f'classname={quoteattr("py" + version.replace(".", "_"))} name={quoteattr(suite)}'
        if status == "ok":
            cases.append(f"    <testcase {attrs}/>")
            continue
        head = f"    <testcase {attrs}>"
        failures += 1
        message = _NOT_XML.sub("", f"{suite} failed on Python {version}; full log: {log_path}")
        cases.append(f"{head}\n      <failure message={quoteattr(message)}>{escape(_tail(log_path))}</failure>\n    </testcase>")
    body = "\n".join(cases)
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<testsuites>\n  <testsuite name={quoteattr(f"release_check.{repo}")} tests="{len(cases)}" failures="{failures}">\n'
        f"{body}\n  </testsuite>\n</testsuites>\n"
    )
    Path(out_path).write_text(xml, encoding="utf-8")


def main(argv) -> int:
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    out_path, repo, raw = argv[0], argv[1], argv[2:]
    entries = []
    for item in raw:
        version, suite, status, log_path = item.split(":", 3)
        entries.append((version, suite, status, log_path))
    write_junit(out_path, repo, entries)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
