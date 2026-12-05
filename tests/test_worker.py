"""Worker の自動実行(scheduled)のテスト。node が無ければスキップ。実行: python tests/test_worker.py"""
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_worker_dispatch():
    if not shutil.which("node"):
        print("SKIP node なし")
        return
    r = subprocess.run(["node", os.path.join(ROOT, "worker", "test_dispatch.mjs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "PASS dispatch" in r.stdout, r.stdout + r.stderr


if __name__ == "__main__":
    test_worker_dispatch()
    print("PASS test_worker")
