"""
Environment loading, Windows system-certificate support, and setup validation.

Run directly from the project root to verify `.env` structure and setup:
    uv run python -m file_manager_agent.env
    uv run python -m file_manager_agent.env --check-api
"""

from __future__ import annotations

import argparse
import os
import ssl
import sys
from pathlib import Path

import certifi
from dotenv import load_dotenv

from file_manager_agent.sandbox import PROJECT_ROOT

_SSL_PATCHED = False
_PLACEHOLDER_PREFIXES = ("sk-your-", "your-", "replace-", "<")
_PLACEHOLDER_VALUES = {"sk-...", "changeme", "todo", "xxx"}


def _enable_windows_system_certs() -> None:
    """Include the Windows OS root store when libraries default to certifi.

    `httpx` (used by `openai`, `langchain-openai`, and `deepeval`) calls
    `ssl.create_default_context(cafile=certifi.where())` whenever SSL_CERT_FILE
    is unset, which skips corporate/enterprise root CAs installed in the
    Windows certificate store. Augmenting only the default certifi context
    preserves full TLS verification and respects explicit SSL_CERT_FILE values.
    """
    global _SSL_PATCHED
    if _SSL_PATCHED or sys.platform != "win32":
        return

    orig_create_default_context = ssl.create_default_context
    certifi_path = certifi.where()

    def _create_default_context_with_os_certs(
        purpose: ssl.Purpose = ssl.Purpose.SERVER_AUTH,
        *,
        cafile: str | bytes | os.PathLike | None = None,
        capath: str | bytes | os.PathLike | None = None,
        cadata: str | bytes | None = None,
    ) -> ssl.SSLContext:
        ctx = orig_create_default_context(
            purpose=purpose, cafile=cafile, capath=capath, cadata=cadata
        )
        if (
            purpose == ssl.Purpose.SERVER_AUTH
            and cafile is not None
            and os.fspath(cafile) == certifi_path
            and not os.environ.get("SSL_CERT_FILE")
            and not os.environ.get("SSL_CERT_DIR")
        ):
            ctx.load_default_certs(purpose)
        return ctx

    ssl.create_default_context = _create_default_context_with_os_certs
    _SSL_PATCHED = True


def load_project_env(env_path: Path | None = None, override: bool = False) -> Path | None:
    """Load the project `.env` file and configure TLS certificates on Windows."""
    target = env_path or (PROJECT_ROOT / ".env")
    loaded = target if target.is_file() and load_dotenv(target, override=override) else None
    if loaded is None and env_path is None:
        load_dotenv(override=override)
    _enable_windows_system_certs()
    return loaded


def _is_placeholder(value: str) -> bool:
    low = value.strip().lower()
    return (
        not low
        or low in _PLACEHOLDER_VALUES
        or any(low.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)
    )


def _mask_secret(value: str) -> str:
    if len(value) <= 8:
        return "***"
    return f"{value[:5]}...{value[-4:]}"


def validate_setup(check_api: bool = False) -> tuple[list[str], list[str]]:
    """Validate `.env`, credentials, optional paths, and (optionally) API access.

    Returns `(checks, errors)`.
    """
    checks: list[str] = []
    errors: list[str] = []

    env_file = PROJECT_ROOT / ".env"
    example_file = PROJECT_ROOT / ".env.example"
    load_project_env(env_file)

    if example_file.is_file():
        checks.append(f"OK   .env.example found: {example_file}")
    else:
        errors.append(f"Missing .env.example at {example_file}")

    if env_file.is_file():
        checks.append(f"OK   .env found: {env_file}")
    else:
        checks.append("WARN .env file not found (checking process environment variables)")

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        errors.append("OPENAI_API_KEY is not set. Copy .env.example to .env and add your key.")
    elif _is_placeholder(api_key):
        errors.append("OPENAI_API_KEY still has a placeholder value. Replace it with a real key in .env.")
    else:
        checks.append(f"OK   OPENAI_API_KEY configured ({_mask_secret(api_key)})")

    base_url = os.getenv("OPENAI_BASE_URL", "").strip()
    if base_url:
        if not base_url.startswith(("http://", "https://")):
            errors.append(f"OPENAI_BASE_URL must start with http:// or https:// (got: {base_url!r})")
        else:
            checks.append(f"OK   OPENAI_BASE_URL={base_url}")

    ssl_cert = os.getenv("SSL_CERT_FILE", "").strip()
    if ssl_cert:
        if Path(ssl_cert).is_file():
            checks.append(f"OK   SSL_CERT_FILE={ssl_cert}")
        else:
            errors.append(f"SSL_CERT_FILE points to a missing file: {ssl_cert}")

    goldens_dir = PROJECT_ROOT / "goldens"
    golden_files = sorted(goldens_dir.glob("*.json"))
    if golden_files:
        checks.append(f"OK   goldens/ found ({len(golden_files)} dataset files)")
    else:
        errors.append(f"No golden JSON files found under {goldens_dir}")

    if check_api and not errors:
        try:
            from openai import OpenAI

            client = OpenAI(max_retries=0, timeout=15.0)
            models = client.models.list()
            count = len(list(models.data))
            checks.append(f"OK   OpenAI API connectivity verified ({count} models accessible)")
        except Exception as e:
            errors.append(f"OpenAI API check failed ({type(e).__name__}: {e})")

    return checks, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate .env and project setup.")
    parser.add_argument(
        "--check-api",
        action="store_true",
        help="Also verify live TLS + API authentication against the configured OpenAI endpoint.",
    )
    args = parser.parse_args()

    checks, errors = validate_setup(check_api=args.check_api)
    for line in checks:
        print(line)
    for err in errors:
        print(f"FAIL {err}")

    if errors:
        print(f"\nSetup validation failed with {len(errors)} error(s).")
        return 1
    print("\nSetup validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
