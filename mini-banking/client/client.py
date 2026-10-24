"""Step 1 CLI: verify client config. Sending TCP requests comes later."""
from __future__ import annotations

import argparse
from server.settings import ConfigError, load_client_settings


def main() -> int:
    parser = argparse.ArgumentParser(description="Mini banking client (Step 1 setup)")
    parser.add_argument("--check-config", action="store_true", help="validate configuration without opening TCP")
    args = parser.parse_args()
    if not args.check_config:
        parser.print_help()
        print("\nClient requests will be implemented in a later substep.")
        return 0
    try:
        cfg = load_client_settings()
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 1
    print("CLIENT CONFIG OK (no network connection attempted)")
    print(f"server={cfg.server_ip}:{cfg.server_port} timeout={cfg.socket_timeout_seconds}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
