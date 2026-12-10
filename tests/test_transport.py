"""Unit tests for the injectable ADB transport."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.google_tv_streamer.transport import (
    AdbTransport,
    connect_streamer,
    prepare_adb_keypath,
)


FIXTURES = Path(__file__).parent / "fixtures"


class FakeDevice:
    """Small adb-shell stand-in used by the transport injection seam."""

    def __init__(self, responses: dict[str, str]) -> None:
        self.connected = False
        self.closed = False
        self.commands: list[str] = []
        self.responses = responses

    def connect(self, *args, **kwargs) -> bool:
        self.connected = True
        return True

    def shell(self, cmd: str) -> str:
        self.commands.append(cmd)
        return self.responses.get(cmd, "")

    def close(self) -> None:
        self.closed = True


def _read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_connect_streamer_parses_now_playing_and_current_app() -> None:
    fake_device = FakeDevice(
        {
            "cat /proc/uptime; dumpsys media_session": _read_fixture("media_session_prime.txt"),
            "dumpsys activity activities": _read_fixture("activities_prime.txt"),
        }
    )

    streamer = connect_streamer(
        "streamer.local",
        device_factory=lambda host, port: fake_device,
    )

    assert fake_device.connected is True
    assert streamer.current_app() == "com.amazon.amazonvideo.livingroom"
    assert streamer.now_playing() == {
        "package": "com.amazon.amazonvideo.livingroom",
        "state": "playing",
        "position_ms": 16016,
        "speed": 1.0,
        "updated_ms": 6042504052,
        "actions": 1049455,
        "title": "PrimeVideo",
        "subtitle": None,
        "position_reliable": True,
    }


def test_commands_are_sent_through_injected_device() -> None:
    fake_device = FakeDevice({})
    streamer = connect_streamer(
        "192.0.2.10",
        port=5555,
        device_factory=lambda host, port: fake_device,
    )

    streamer.launch_deeplink("https://example.com/watch?id=abc")
    streamer.key_event("KEYCODE_MEDIA_PLAY_PAUSE")

    assert fake_device.commands == [
        "am start -a android.intent.action.VIEW -d 'https://example.com/watch?id=abc'",
        "input keyevent KEYCODE_MEDIA_PLAY_PAUSE",
    ]


def test_now_playing_falls_back_to_audio_owner() -> None:
    fake_device = FakeDevice(
        {
            "cat /proc/uptime; dumpsys media_session": _read_fixture("media_session_dropout.txt"),
            "dumpsys activity activities": _read_fixture("activities_dropout.txt"),
        }
    )

    streamer = connect_streamer("streamer.local", device_factory=lambda host, port: fake_device)

    assert streamer.current_app() == "com.collegehumor.chdropout"
    assert streamer.now_playing() == {
        "package": "com.collegehumor.chdropout",
        "state": "playing",
        "position_ms": None,
        "actions": 0,
        "title": None,
        "subtitle": None,
        "position_reliable": False,
    }


def test_transport_reconnects_after_broken_socket() -> None:
    first_device = FakeDevice({})
    second_device = FakeDevice({"dumpsys activity activities": "  ResumedActivity: ActivityRecord{1 u0 com.netflix.ninja/.MainActivity t1}\n"})
    devices = iter([first_device, second_device])

    def failing_shell(cmd: str) -> str:
        raise ConnectionResetError("connection reset by peer")

    first_device.shell = failing_shell  # type: ignore[method-assign]

    streamer = connect_streamer("streamer.local", device_factory=lambda host, port: next(devices))

    assert streamer.current_app() == "com.netflix.ninja"
    assert first_device.closed is True
    assert second_device.connected is True


def test_transport_closes_on_timeout_and_reconnects_on_next_call() -> None:
    first_device = FakeDevice({})
    second_device = FakeDevice({"dumpsys activity activities": "  ResumedActivity: ActivityRecord{1 u0 com.netflix.ninja/.MainActivity t1}\n"})
    devices = iter([first_device, second_device])

    def timing_out_shell(cmd: str) -> str:
        raise TimeoutError("timed out")

    first_device.shell = timing_out_shell  # type: ignore[method-assign]

    streamer = connect_streamer("streamer.local", device_factory=lambda host, port: next(devices))

    with pytest.raises(TimeoutError):
        streamer.current_app()

    assert first_device.closed is True
    assert streamer.current_app() == "com.netflix.ninja"
    assert second_device.connected is True


def test_transport_raises_when_connect_returns_false() -> None:
    device = FakeDevice({})
    device.connect = lambda *args, **kwargs: False  # type: ignore[method-assign]

    with pytest.raises(ConnectionError):
        connect_streamer("streamer.local", device_factory=lambda host, port: device)

    assert device.closed is True


def test_transport_shell_requires_initial_connect() -> None:
    transport = AdbTransport("streamer.local", device_factory=lambda host, port: FakeDevice({}))

    with pytest.raises(RuntimeError, match="not connected"):
        transport.shell("dumpsys activity activities")


def test_prepare_adb_keypath_migrates_legacy_key(tmp_path: Path) -> None:
    legacy = tmp_path / "legacy" / "adbkey"
    legacy.parent.mkdir()
    legacy.write_text("PRIVATE", encoding="utf-8")
    Path(f"{legacy}.pub").write_text("PUBLIC", encoding="utf-8")
    target = tmp_path / "storage" / "google_tv_streamer_adbkey"

    resolved = prepare_adb_keypath(target, legacy_keypath=legacy)

    assert resolved == str(target)
    assert target.read_text(encoding="utf-8") == "PRIVATE"
    assert Path(f"{target}.pub").read_text(encoding="utf-8") == "PUBLIC"


def test_prepare_adb_keypath_preserves_existing_target(tmp_path: Path) -> None:
    legacy = tmp_path / "legacy" / "adbkey"
    legacy.parent.mkdir()
    legacy.write_text("OLD", encoding="utf-8")
    target = tmp_path / "storage" / "google_tv_streamer_adbkey"
    target.parent.mkdir()
    target.write_text("NEW", encoding="utf-8")

    resolved = prepare_adb_keypath(target, legacy_keypath=legacy)

    assert resolved == str(target)
    assert target.read_text(encoding="utf-8") == "NEW"
