"""ADB transport for Google TV Streamer devices."""

from __future__ import annotations

from collections.abc import Callable
import logging
from pathlib import Path
import shutil
import threading
from typing import Any

try:
    from .adb import GoogleTVStreamerADB
except ImportError:
    from adb import GoogleTVStreamerADB


_LOGGER = logging.getLogger(__name__)

ADB_AUTH_TIMEOUT_S = 30.0
ADB_TRANSPORT_TIMEOUT_S = 5.0


def _build_exception_tuples() -> tuple[tuple[type[BaseException], ...], tuple[type[BaseException], ...]]:
    base_reconnectable: list[type[BaseException]] = [
        BrokenPipeError,
        ConnectionAbortedError,
        ConnectionResetError,
        EOFError,
    ]
    base_connection: list[type[BaseException]] = [
        OSError,
        TimeoutError,
        EOFError,
        RuntimeError,
        ValueError,
    ]
    try:
        from adb_shell import exceptions as adb_exceptions
    except ImportError:
        return tuple(base_connection), tuple(base_reconnectable)

    base_reconnectable.extend(
        [
            adb_exceptions.AdbConnectionError,
            adb_exceptions.InvalidChecksumError,
            adb_exceptions.InvalidCommandError,
            adb_exceptions.InvalidResponseError,
        ]
    )
    base_connection.extend(
        [
            adb_exceptions.AdbCommandFailureException,
            adb_exceptions.AdbConnectionError,
            adb_exceptions.AdbTimeoutError,
            adb_exceptions.DeviceAuthError,
            adb_exceptions.InvalidChecksumError,
            adb_exceptions.InvalidCommandError,
            adb_exceptions.InvalidResponseError,
            adb_exceptions.TcpTimeoutException,
        ]
    )
    return tuple(dict.fromkeys(base_connection)), tuple(dict.fromkeys(base_reconnectable))


ADB_CONNECTION_EXCEPTIONS, ADB_RECONNECTABLE_EXCEPTIONS = _build_exception_tuples()


def prepare_adb_keypath(
    target_keypath: str | Path,
    legacy_keypath: str | Path | None = None,
) -> str:
    """Return a persistent ADB key path, migrating an existing legacy key if needed."""
    target = Path(target_keypath).expanduser()
    if target.exists():
        return str(target)

    legacy = (
        Path(legacy_keypath).expanduser()
        if legacy_keypath is not None
        else Path.home() / ".android" / "adbkey"
    )
    if legacy != target and legacy.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy, target)
        legacy_pub = Path(f"{legacy}.pub")
        if legacy_pub.exists():
            shutil.copy2(legacy_pub, Path(f"{target}.pub"))
    return str(target)


class AdbTransport:
    """TCP ADB transport with injectable device construction."""

    def __init__(
        self,
        host: str,
        port: int = 5555,
        keypath: str | None = None,
        device_factory: Callable[[str, int], Any] | None = None,
        signer: Any | None = None,
    ) -> None:
        """Create a transport for host:port.

        device_factory is kept injectable so tests can run without adb-shell or
        a live streamer.
        """

        self.host = host
        self.port = port
        self.keypath = keypath
        self.signer = signer
        self._device_factory = device_factory or self._default_device_factory
        self._device: Any | None = None
        self._connected_once = False
        self._lock = threading.RLock()

    def connect(self) -> bool | None:
        """Connect to the ADB device and keep it for shell calls."""
        with self._lock:
            self._connected_once = True
            return self._connect_locked()

    def _connect_locked(self) -> bool | None:
        self._close_locked()
        device = self._device_factory(self.host, self.port)
        try:
            if self.signer is not None:
                result = device.connect(rsa_keys=[self.signer], auth_timeout_s=ADB_AUTH_TIMEOUT_S)
            else:
                result = device.connect()
        except Exception:
            self._safe_close_device(device)
            raise
        if result is False:
            self._safe_close_device(device)
            raise ConnectionError(f"Failed to connect to ADB device at {self.host}:{self.port}")
        self._device = device
        return result

    def shell(self, cmd: str) -> str:
        """Run a shell command on the connected device, reconnecting if needed."""
        with self._lock:
            if self._device is None:
                if not self._connected_once:
                    raise RuntimeError("ADB transport is not connected")
                self._connect_locked()
            elif getattr(self._device, "available", True) is False:
                self._connect_locked()

            try:
                return self._device.shell(cmd)
            except ADB_RECONNECTABLE_EXCEPTIONS:
                self._connect_locked()
                return self._device.shell(cmd)
            except ADB_CONNECTION_EXCEPTIONS:
                self._close_locked()
                raise

    def close(self) -> None:
        """Close the underlying device connection if one is open."""
        with self._lock:
            self._connected_once = False
            self._close_locked()

    def _close_locked(self) -> None:
        if self._device is not None:
            self._safe_close_device(self._device)
            self._device = None

    @staticmethod
    def _safe_close_device(device: Any) -> None:
        close = getattr(device, "close", None)
        if callable(close):
            try:
                close()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Ignoring error closing ADB device: %s", err)

    def _default_device_factory(self, host: str, port: int) -> Any:
        """Build the real adb-shell TCP device and RSA signer lazily."""

        from adb_shell.adb_device import AdbDeviceTcp
        from adb_shell.auth.keygen import keygen
        from adb_shell.auth.sign_pythonrsa import PythonRSASigner

        keypath = Path(self.keypath).expanduser() if self.keypath else Path.home() / ".android" / "adbkey"
        if not keypath.exists():
            keypath.parent.mkdir(parents=True, exist_ok=True)
            keygen(str(keypath))

        self.signer = PythonRSASigner.FromRSAKeyPath(str(keypath))
        return AdbDeviceTcp(host, port, default_transport_timeout_s=ADB_TRANSPORT_TIMEOUT_S)


def connect_streamer(
    host: str,
    port: int = 5555,
    keypath: str | None = None,
    device_factory: Callable[[str, int], Any] | None = None,
) -> GoogleTVStreamerADB:
    """Connect to a streamer and return the shell-command client."""

    transport = AdbTransport(host, port, keypath=keypath, device_factory=device_factory)
    transport.connect()
    client = GoogleTVStreamerADB(shell_runner=transport.shell)
    client._transport = transport
    return client


def make_shell_runner(
    host: str,
    port: int = 5555,
    keypath: str | None = None,
    device_factory: Callable[[str, int], Any] | None = None,
) -> Callable[[str], str]:
    """Return a connected shell runner callable for lower-level integrations."""

    transport = AdbTransport(host, port, keypath=keypath, device_factory=device_factory)
    transport.connect()

    def shell_runner(cmd: str) -> str:
        return transport.shell(cmd)

    shell_runner._transport = transport
    return shell_runner
