"""Step 9: bounded thread-per-client banking server with defensive error handling."""
from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable

from server.client_handler import handle_client, send_error_response
from server.logger_config import get_event_logger, log_event
from server.settings import ServerSettings


def serve_forever(
    settings: ServerSettings,
    *,
    stop_event: threading.Event | None = None,
    on_listening: Callable[[tuple[str, int]], None] | None = None,
    on_admitted: Callable[[tuple[str, int]], None] | None = None,
) -> None:
    """Serve concurrently with MAX_CLIENTS active permits and safe JSON errors."""
    # Configuration errors (including unwritable log path) fail BEFORE bind.
    get_event_logger(settings.log_path, max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count)
    stop_event = stop_event if stop_event is not None else threading.Event()
    permits = threading.BoundedSemaphore(value=settings.max_clients)
    workers: set[threading.Thread] = set()
    workers_lock = threading.Lock()

    def worker(connection: socket.socket, peer: tuple[str, int]) -> None:
        try:
            with connection:
                try:
                    handle_client(connection, peer, settings)
                except Exception as exc:
                    # A failed worker must not terminate the listener.
                    log_event(settings.log_path, "worker_exception", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, level="ERROR",
                              error_code="INTERNAL_ERROR", exception_type=type(exc).__name__, client_ip=peer[0])
                    try:
                        send_error_response(connection, "INTERNAL_ERROR", "Unexpected server error")
                    except OSError:
                        pass
        finally:
            permits.release()
            with workers_lock:
                workers.discard(threading.current_thread())

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((settings.host, settings.port))
            listener.listen(settings.max_clients)
            listener.settimeout(0.2)
            address = listener.getsockname()
            log_event(settings.log_path, "server_started", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, port=address[1], max_clients=settings.max_clients)
            print(
                f"[STEP 9] TCP listening on {address[0]}:{address[1]} "
                f"(threaded; max_clients={settings.max_clients})", flush=True,
            )
            if on_listening is not None:
                on_listening((address[0], address[1]))
            while not stop_event.is_set():
                try:
                    connection, peer = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    if stop_event.is_set():
                        break
                    raise
                if not permits.acquire(blocking=False):
                    refused_at = time.monotonic()
                    with connection:
                        connection.settimeout(0.5)
                        try:
                            send_error_response(connection, "SERVER_BUSY", "Maximum number of active clients reached")
                        except OSError:
                            pass
                    log_event(settings.log_path, "connection_rejected", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, level="WARNING", error_code="SERVER_BUSY", client_ip=peer[0], result="error", latency_ms=round((time.monotonic() - refused_at) * 1000, 3))
                    continue
                thread = threading.Thread(
                    target=worker, args=(connection, peer),
                    name=f"bank-client-{peer[0]}:{peer[1]}", daemon=False,
                )
                with workers_lock:
                    workers.add(thread)
                try:
                    thread.start()
                except RuntimeError:
                    with workers_lock:
                        workers.discard(thread)
                    permits.release()
                    with connection:
                        connection.settimeout(0.5)
                        try:
                            send_error_response(connection, "SERVER_BUSY", "Cannot start a worker")
                        except OSError:
                            pass
                    log_event(settings.log_path, "worker_start_failed", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count, level="ERROR", error_code="SERVER_BUSY", client_ip=peer[0], result="error", latency_ms=0.0)
                    continue
                if on_admitted is not None:
                    on_admitted(peer)
    finally:
        # Avoid abandoning ongoing money transactions on planned shutdown.
        with workers_lock:
            remaining = list(workers)
        for thread in remaining:
            thread.join()
        log_event(settings.log_path, "server_stopped", max_bytes=settings.log_max_bytes, backup_count=settings.log_backup_count)
