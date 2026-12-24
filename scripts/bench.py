#!/usr/bin/env python3
"""Measure what the cage costs.

Creates two venvs in a temp directory, a plain one and a caged one, and
times the same commands in both. Run it with `make bench`. It needs uv,
bubblewrap and the network (or pytest in the uv cache).
"""

import argparse
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHILDREN = (
    "import subprocess, sys\n"
    "for _ in range(20):\n"
    "    subprocess.run([sys.executable, '-c', 'pass'], check=True)\n"
)

RUNS = 30


def sh(cmd, env):
    subprocess.run(cmd, env=env, check=True, stdout=subprocess.DEVNULL)


def make_venvs(tmp, env):
    python = os.path.realpath(sys.executable)
    for name in ("plain", "caged"):
        venv = os.path.join(tmp, name, ".venv")
        sh(["uv", "venv", "-q", "--python", python, venv], env)
        sh(["uv", "pip", "install", "-q", "--python", venv, "pytest"], env)

    launcher = os.path.join(REPO, "venvcage.py")
    sh([python, launcher, "install", os.path.join(tmp, "caged")], env)


def timeit(project, code, env):
    cmd = [os.path.join(project, ".venv", "bin", "python"), "-c", code]
    # Warm up, and let Python write its .pyc files.
    subprocess.run(cmd, cwd=project, env=env, check=True)
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        subprocess.run(cmd, cwd=project, env=env, check=True)
        times.append(time.perf_counter() - start)
    return statistics.median(times) * 1000


def parse_cli():
    global RUNS

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "-n",
        "--runs",
        type=int,
        default=RUNS,
        help="how many times each command runs (default: %(default)s)",
    )
    args = parser.parse_args()
    RUNS = args.runs


def main():
    parse_cli()
    tmp = tempfile.mkdtemp(prefix="venvcage-bench-")
    env = dict(os.environ, XDG_CONFIG_HOME=os.path.join(tmp, "config"))
    for name in ("VIRTUAL_ENV", "PYTHONPYCACHEPREFIX"):
        env.pop(name, None)
    cached = dict(env, PYTHONPYCACHEPREFIX=os.path.join(tmp, "pycache"))
    cases = (
        ("python -c pass", "pass", env),
        ("import pytest", "import pytest", env),
        ("import pytest, PYTHONPYCACHEPREFIX", "import pytest", cached),
        ("20 child pythons", CHILDREN, env),
    )

    try:
        make_venvs(tmp, env)
        title = f"median of {RUNS} runs"
        print(f"{title:<36}{'plain':>10}{'caged':>10}")
        for label, code, case_env in cases:
            # Plain first: it fills the stdlib part of the bytecode
            # cache, which is read-only in the sandbox.
            plain = timeit(os.path.join(tmp, "plain"), code, case_env)
            caged = timeit(os.path.join(tmp, "caged"), code, case_env)
            print(f"{label:<36}{plain:>7.0f} ms{caged:>7.0f} ms")
    finally:
        shutil.rmtree(tmp)
        # The bytecode cache venvcage made for the caged venv.
        cache = os.path.expanduser("~/.cache/venvcage/pycache") + tmp
        shutil.rmtree(cache, ignore_errors=True)


if __name__ == "__main__":
    main()
