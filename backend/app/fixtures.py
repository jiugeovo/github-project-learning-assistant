"""Small, deterministic teaching fixtures. They are not upstream snapshots."""

from __future__ import annotations

import hashlib


FIXTURES: dict[str, dict[str, str]] = {
    "dbader/schedule": {
        "README.rst": """schedule — offline teaching fixture
===================================
This reduced example demonstrates a Scheduler and Job.
It is synthetic sample code, not a copy of the upstream repository.
Read schedule/__init__.py for the public API and test_schedule.py for usage.
""",
        "pyproject.toml": """[project]
name = "schedule-offline-example"
version = "0.0.0"
description = "Synthetic fixture for repository-learning tests"
""",
        "schedule/__init__.py": """\"\"\"Minimal in-process scheduler used only as an offline learning fixture.\"\"\"

class Job:
    def __init__(self, interval, scheduler):
        self.interval = interval
        self.scheduler = scheduler
        self.job_func = None

    def do(self, job_func):
        self.job_func = job_func
        self.scheduler.jobs.append(self)
        return self

    def run(self):
        return self.job_func()


class Scheduler:
    def __init__(self):
        self.jobs = []

    def every(self, interval=1):
        return Job(interval, self)

    def run_pending(self):
        for job in list(self.jobs):
            job.run()


default_scheduler = Scheduler()


def every(interval=1):
    return default_scheduler.every(interval)


def run_pending():
    return default_scheduler.run_pending()
""",
        "test_schedule.py": """from schedule import Scheduler


def test_job_registration_and_execution():
    scheduler = Scheduler()
    calls = []
    scheduler.every().do(lambda: calls.append("called"))
    scheduler.run_pending()
    assert calls == ["called"]
""",
        "examples/simple.py": """import schedule

schedule.every().do(lambda: print("hello"))
schedule.run_pending()
""",
    },
    "pypa/sampleproject": {
        "README.md": """# sampleproject — offline teaching fixture

A synthetic Python package example with a console-script entry point.
This is not a copy of the upstream repository.
Start with pyproject.toml, then src/sample/__init__.py and tests/test_simple.py.
""",
        "pyproject.toml": """[project]
name = "sampleproject-offline-example"
version = "0.0.0"

[project.scripts]
sample = "sample:main"

[build-system]
requires = ["setuptools"]
build-backend = "setuptools.build_meta"
""",
        "src/sample/__init__.py": """\"\"\"Public entry point for the synthetic sample package.\"\"\"

def main():
    print("Hello from the sample package")
""",
        "src/sample/simple.py": """def add_one(number):
    return number + 1
""",
        "tests/test_simple.py": """from sample.simple import add_one


def test_add_one():
    assert add_one(4) == 5
""",
    },
}


def blob_sha(content: str) -> str:
    payload = content.encode("utf-8")
    return hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest()


def fixture_commit(full_name: str) -> str:
    files = FIXTURES[full_name]
    manifest = "\n".join(f"{path}:{blob_sha(content)}" for path, content in sorted(files.items()))
    return hashlib.sha1(("synthetic-offline:" + manifest).encode()).hexdigest()
