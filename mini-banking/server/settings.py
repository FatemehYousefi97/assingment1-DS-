"""Strict, standard-library-only configuration for the Mini Banking project.

The .env format is deliberately simple (KEY=VALUE, blank lines and # comments).
We do not use shell evaluation or any third-party configuration package.
This is a Step 1 implementation, not a TCP or database implementation.
"""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv4Address, AddressValueError
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ConfigError(ValueError):
    """An environment configuration entry is missing or invalid."""


def read_env_file(path: Path) -> dict[str, str]:
    """Read the project's KEY=VALUE subset of .env without executing input."""
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")

    result: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ConfigError(f"{path.name}:{number}: expected KEY=VALUE")
        key, value = (part.strip() for part in line.split("=", 1))
        if not key.isidentifier() or not key.isupper():
            raise ConfigError(f"{path.name}:{number}: invalid KEY: {key!r}")
        if key in result:
            raise ConfigError(f"{path.name}:{number}: duplicate setting: {key}")
        if not value:
            raise ConfigError(f"{path.name}:{number}: empty setting: {key}")
        result[key] = value
    return result


def _required(values: dict[str, str], name: str) -> str:
    try:
        return values[name]
    except KeyError as exc:
        raise ConfigError(f"Missing setting: {name}") from exc


def _int_setting(values: dict[str, str], name: str, low: int, high: int) -> int:
    raw = _required(values, name)
    try:
        number = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if not low <= number <= high:
        raise ConfigError(f"{name} must be between {low} and {high}")
    return number


def _optional_int_setting(values: dict[str, str], name: str, default: int, low: int, high: int) -> int:
    if name not in values:
        return default
    return _int_setting(values, name, low, high)


def _ipv4(values: dict[str, str], key: str) -> str:
    value = _required(values, key)
    try:
        IPv4Address(value)
    except AddressValueError as exc:
        raise ConfigError(f"{key} must be an IPv4 address") from exc
    return value


def _data_path(values: dict[str, str], key: str, project_root: Path) -> Path:
    value = Path(_required(values, key))
    root = project_root.resolve()
    candidate = (root / value).resolve()
    if value.is_absolute() or not candidate.is_relative_to(root):
        raise ConfigError(f"{key} must be a path inside the project folder")
    return candidate


@dataclass(frozen=True)
class ServerSettings:
    host: str
    port: int
    max_clients: int
    db_path: Path
    log_path: Path
    socket_timeout_seconds: int
    db_busy_timeout_ms: int
    max_request_bytes: int
    log_max_bytes: int = 1_048_576
    log_backup_count: int = 3


@dataclass(frozen=True)
class ClientSettings:
    server_ip: str
    server_port: int
    socket_timeout_seconds: int


def load_server_settings(config_path: Path | None = None, *, project_root: Path = PROJECT_ROOT) -> ServerSettings:
    """Load local server config. No DB file or listener is created here."""
    path = config_path or (project_root / "config" / "server.env")
    values = read_env_file(path)
    return ServerSettings(
        host=_ipv4(values, "SERVER_HOST"),
        port=_int_setting(values, "SERVER_PORT", 1, 65535),
        max_clients=_int_setting(values, "MAX_CLIENTS", 1, 10000),
        db_path=_data_path(values, "DB_PATH", project_root),
        log_path=_data_path(values, "LOG_PATH", project_root),
        socket_timeout_seconds=_int_setting(values, "SOCKET_TIMEOUT_SECONDS", 1, 3600),
        db_busy_timeout_ms=_int_setting(values, "DB_BUSY_TIMEOUT_MS", 1, 120000),
        max_request_bytes=_int_setting(values, "MAX_REQUEST_BYTES", 128, 1048576),
        log_max_bytes=_optional_int_setting(values, "LOG_MAX_BYTES", 1_048_576, 1024, 100_000_000),
        log_backup_count=_optional_int_setting(values, "LOG_BACKUP_COUNT", 3, 1, 20),
    )


def load_client_settings(config_path: Path | None = None, *, project_root: Path = PROJECT_ROOT) -> ClientSettings:
    path = config_path or (project_root / "config" / "client.env")
    values = read_env_file(path)
    return ClientSettings(
        server_ip=_ipv4(values, "SERVER_IP"),
        server_port=_int_setting(values, "SERVER_PORT", 1, 65535),
        socket_timeout_seconds=_int_setting(values, "SOCKET_TIMEOUT_SECONDS", 1, 3600),
    )
