"""Bootstrap and launch the local studio on one loopback port."""

import argparse
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONT = ROOT / "frontend"
BACK = ROOT / "backend"
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
CACHE = ROOT / ".runtime" / "startup"


def fingerprint(paths):
    digest = hashlib.sha256()
    for item in sorted(paths):
        if item.is_file():
            digest.update(str(item.relative_to(ROOT)).encode())
            digest.update(hashlib.sha256(item.read_bytes()).digest())
    return digest.hexdigest()


def ensure(name, files, target, run, force):
    stamp = CACHE / name
    expected = fingerprint(files)
    if (
        force
        or not target.is_file()
        or not stamp.exists()
        or stamp.read_text().strip() != expected
    ):
        run()
        stamp.write_text(expected, encoding="ascii")


def prepare(force):
    CACHE.mkdir(exist_ok=True, parents=True)
    if not PYTHON.exists():
        venv.EnvBuilder(with_pip=True).create(ENV)
        force = True
    requirements = BACK / "requirements.txt"
    ensure(
        "api",
        [requirements, ENV / "pyvenv.cfg"],
        PYTHON,
        lambda: subprocess.run(
            [PYTHON, "-m", "pip", "install", "-r", requirements], check=True
        ),
        force,
    )
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise RuntimeError("未找到 npm，请先安装 Node.js 和 npm")

    def frontend(*args):
        # Local standalone serving always expects the root base URL.
        env = {**os.environ, "LEILI_WEB_BASE": "/"}
        subprocess.run([npm, *args], cwd=FRONT, env=env, check=True)

    manifests = [FRONT / "package.json", FRONT / "package-lock.json"]
    ensure(
        "packages",
        manifests,
        FRONT / "node_modules/vite/bin/vite.js",
        lambda: frontend("ci", "--include=dev", "--no-audit", "--no-fund"),
        force,
    )
    inputs = [
        *manifests,
        FRONT / "index.html",
        FRONT / "vite.config.ts",
        FRONT / "tsconfig.json",
    ]
    for folder in ["src", "public"]:
        inputs.extend((FRONT / folder).rglob("*"))
    ensure(
        "ui", inputs, FRONT / "dist/index.html", lambda: frontend("run", "build"), force
    )


def main():
    parser = argparse.ArgumentParser(description="磊励创作 · 本地工作台")
    parser.add_argument("--port", type=int, default=5178)
    parser.add_argument("--rebuild", action="store_true", help="重新安装依赖并构建")
    parser.add_argument("--prepare-only", action="store_true", help="只安装和构建")
    options = parser.parse_args()
    if sys.version_info < (3, 11):  # noqa: UP036 - bootstrap may be run by an older system Python
        parser.error("需要 Python 3.11+，建议使用 Python 3.13")
    if not 1 <= options.port <= 65535:
        parser.error("端口应为 1–65535")
    host = "127.0.0.1"
    if not options.prepare_only:
        with socket.socket() as probe:
            try:
                probe.bind((host, options.port))
            except OSError:
                parser.error(
                    f"端口 {options.port} 不可用，请停止已有进程或使用 --port 指定其他端口"
                )
    prepare(options.rebuild)
    if options.prepare_only:
        return
    print(f"磊励创作 http://{host}:{options.port}/create/product-image-set", flush=True)
    # Launch uvicorn in the virtual environment. A single Ctrl+C stops the app and its local dispatcher.
    subprocess.run(
        [
            PYTHON,
            "-m",
            "uvicorn",
            "app.local:standalone",
            "--factory",
            "--no-proxy-headers",
            "--host",
            host,
            "--port",
            str(options.port),
        ],
        cwd=BACK,
        check=True,
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"启动失败，请检查上方输出。{exc}")
