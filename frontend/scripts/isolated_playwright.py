"""Run Playwright against disposable services using the project Python environment."""

import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

FRONTEND = Path(__file__).resolve().parents[1]
BACKEND = FRONTEND.parent / "backend"
MODULES = FRONTEND.parent / "node_modules"
LOOPBACK = "127.0.0.1"


def docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True).strip()


@contextmanager
def container(image: str, *args: str):
    # Docker allocates private loopback ports. No Compose services or volumes.
    cid = docker("run", "--rm", "-d", *args, image)
    try:
        yield cid
    finally:
        docker("stop", cid)
        if docker("ps", "-aq", "--filter", f"id={cid}"):
            raise RuntimeError(f"Test container still exists: {cid}")
        print(f"Removed {image} test container {cid[:12]}", flush=True)


def port(cid: str, internal: int) -> str:
    return docker("port", cid, f"{internal}/tcp").rsplit(":", 1)[1]


def free_port() -> str:
    with socket.socket() as sock:
        sock.bind((LOOPBACK, 0))
        return str(sock.getsockname()[1])


@contextmanager
def service(*command: str | Path, cwd: Path):
    process = subprocess.Popen(command, cwd=cwd)
    try:
        yield process
    finally:
        if process.poll() is None:
            # Windows virtualenv launchers can have a separate Python child.
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
            else:
                process.terminate()
        process.wait(timeout=10)


def wait_http(url: str) -> None:
    for _ in range(120):
        try:
            with urlopen(url, timeout=1):
                return
        except OSError:
            time.sleep(0.25)
    raise RuntimeError(f"Test service unavailable: {url}")


def run_worker() -> None:
    # Inject one deterministic platform rejection inside this test process only.
    from app import listing_adapters, rpa_worker, worker

    adapter = listing_adapters.MockAdapter
    publish = adapter.publish

    def publish_once(self, payload, merchant_sku, idempotency_key):
        if self.attempt_no == 1 and payload["name"].startswith("E2E首次失败-"):
            raise listing_adapters.PlatformRejected()
        return publish(self, payload, merchant_sku, idempotency_key)

    adapter.publish = publish_once
    # Exercise the real RPA claim / failure / retry flow with a named test product.
    execute = rpa_worker._execute

    def execute_once(bind, job, fault, clock):
        if (
            job.scenario == "listing_form"
            and job.attempt_no == 1
            and job.payload["products"][0]["name"].startswith("E2E影刀重试-")
        ):
            fault = "fail"
        execute(bind, job, fault, clock)

    rpa_worker._execute = execute_once
    worker.main()


def main() -> int:
    password = secrets.token_hex(16)
    os.environ["POSTGRES_PASSWORD"] = password
    with ExitStack() as stack:
        temp = Path(stack.enter_context(TemporaryDirectory(prefix="ecommerce-e2e-")))
        db = stack.enter_context(
            container(
                "postgres:18",
                "-e",
                "POSTGRES_PASSWORD",
                "-e",
                "POSTGRES_DB=e2e",
                "--tmpfs",
                "/var/lib/postgresql",
                "-p",
                f"{LOOPBACK}::5432",
            )
        )
        mail = stack.enter_context(
            container(
                "axllent/mailpit:latest",
                "-p",
                f"{LOOPBACK}::1025",
                "-p",
                f"{LOOPBACK}::8025",
            )
        )
        db_port = port(db, 5432)
        api_port, web_port = free_port(), free_port()
        api = f"http://{LOOPBACK}:{api_port}"
        web = f"http://{LOOPBACK}:{web_port}"
        mailbox = f"http://{LOOPBACK}:{port(mail, 8025)}"
        os.environ.update(
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONPATH=os.pathsep.join([str(BACKEND), str(FRONTEND / "scripts")]),
            FASTAPI_ENV="development",
            PROJECT_NAME="Ecommerce E2E",
            DATABASE_URL=f"postgresql://postgres:{password}@{LOOPBACK}:{db_port}/e2e",
            SECRET_KEY=secrets.token_hex(32),
            FIRST_SUPERUSER="admin@example.com",
            FIRST_SUPERUSER_PASSWORD=secrets.token_hex(16),
            SMTP_HOST=LOOPBACK,
            SMTP_PORT=port(mail, 1025),
            SMTP_TLS="false",
            SMTP_SSL="false",
            EMAILS_FROM_EMAIL="e2e@example.com",
            MAILPIT_HOST=mailbox,
            COMPARISON_PROVIDER="mock",
            LISTING_PROVIDER="mock",
            SUPPORT_LLM_PROVIDER="mock",
            RPA_EXECUTOR="mock",
            RPA_EXPORT_ROOT=str(temp / "rpa-exports"),
            PLAYWRIGHT_RPA_FAILURE="1",
            FRONTEND_HOST=web,
            VITE_API_URL=api,
            PLAYWRIGHT_BASE_URL=web,
            PLAYWRIGHT_ISOLATED_DB="1",
            PLAYWRIGHT_LISTING_FAILURE="1",
        )
        wait_http(mailbox)
        for _ in range(60):
            if (
                subprocess.call(
                    [
                        "docker",
                        "exec",
                        db,
                        "pg_isready",
                        "-h",
                        LOOPBACK,
                        "-U",
                        "postgres",
                        "-d",
                        "e2e",
                    ],
                    stdout=subprocess.DEVNULL,
                )
                == 0
            ):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Test database unavailable")

        python = sys.executable
        subprocess.run(
            [python, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True
        )
        subprocess.run([python, "-m", "app.initial_data"], cwd=temp, check=True)
        stack.enter_context(
            service(
                python,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                LOOPBACK,
                "--port",
                api_port,
                "--log-level",
                "warning",
                cwd=temp,
            )
        )
        worker = stack.enter_context(
            service(
                python,
                "-c",
                "from isolated_playwright import run_worker; run_worker()",
                cwd=temp,
            )
        )
        stack.enter_context(
            service(
                "node",
                MODULES / "vite/bin/vite.js",
                "--host",
                LOOPBACK,
                "--port",
                web_port,
                "--strictPort",
                cwd=FRONTEND,
            )
        )
        wait_http(f"{api}/api/v1/utils/health-check/")
        wait_http(web)
        if worker.poll() is not None:
            raise RuntimeError("Test worker exited")
        # Keep auth state, reports and any failure artifacts inside the temporary directory.
        return subprocess.call(
            [
                "node",
                MODULES / "@playwright/test/cli.js",
                "test",
                "--config",
                FRONTEND / "playwright.config.ts",
                "--workers=1",
                "--reporter=list",
                "--output",
                temp / "results",
                *sys.argv[1:],
            ],
            cwd=temp,
        )


if __name__ == "__main__":
    sys.exit(main())
