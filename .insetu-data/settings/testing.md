---
commands:
  unit:
    template: "python3 tests/run_unit_tests.py {tests} --junitxml={junit_xml}"
    timeout: 600
  release:
    template: "bash scripts/release_check.sh --junitxml={junit_xml}"
    timeout: 2400
---

Test commands that inSetu's Tests tab may run for this repository (ADR 0108). A person approves each template once in the Tests tab before it runs; a changed template needs a new approval.

`release` runs the pre-release check (`scripts/release_check.sh`): the unit and fitness suites on every Python version the CI gate uses, each in its own cached environment, reported as one result per version and suite. It needs uv. The template starts with `bash` because the runner looks a program up from the server's folder, not the repository's, so a bare `scripts/...` path is not found there. Pick it in the Tests tab with this repository selected; it takes several minutes, longer on the first run.
