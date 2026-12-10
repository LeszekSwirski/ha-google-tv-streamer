"""Tests for Google TV Streamer setup and unload."""

from __future__ import annotations

from unittest.mock import AsyncMock, Mock, patch

from adb_shell.exceptions import AdbTimeoutError, TcpTimeoutException
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.storage import STORAGE_DIR
from homeassistant.helpers.update_coordinator import UpdateFailed
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.google_tv_streamer.const import ADB_KEY_FILENAME, DOMAIN, PLATFORMS


async def test_setup_and_unload_entry(hass):
    """Test setup stores runtime state, forwards platforms, and unloads cleanly."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Living Room TV",
        data={CONF_HOST: "192.0.2.10", CONF_PORT: 5555},
        entry_id="test-entry",
        unique_id="192.0.2.10",
    )
    entry.add_to_hass(hass)
    adb = Mock()
    adb.current_app.return_value = "com.google.android.youtube.tv"
    adb.now_playing.return_value = None
    expected_keypath = hass.config.path(STORAGE_DIR, ADB_KEY_FILENAME)

    with (
        patch("custom_components.google_tv_streamer.connect_streamer", return_value=adb) as connect,
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock(return_value=True)) as forward,
        patch.object(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=True)) as unload,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert DOMAIN in hass.data
        assert hass.data[DOMAIN][entry.entry_id]["adb"] is adb
        assert "coordinator" in hass.data[DOMAIN][entry.entry_id]
        connect.assert_called_once_with("192.0.2.10", 5555, keypath=expected_keypath)
        forward.assert_awaited_once_with(entry, [platform for platform in PLATFORMS])

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    adb.close.assert_called_once_with()
    unload.assert_awaited_once_with(entry, [platform for platform in PLATFORMS])
    assert entry.entry_id not in hass.data.get(DOMAIN, {})


@pytest.mark.parametrize(
    "exc",
    [
        OSError("No route to host"),
        TcpTimeoutException("Reading from 192.0.2.10:5555 timed out (30.0 seconds)"),
        AdbTimeoutError("ADB connect timed out"),
    ],
)
async def test_setup_entry_retries_when_tv_is_unreachable(hass, exc):
    """Test setup enters SETUP_RETRY (ConfigEntryNotReady) instead of setup_error."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Living Room TV",
        data={CONF_HOST: "192.0.2.10", CONF_PORT: 5555},
        entry_id="test-entry-retry",
        unique_id="192.0.2.10",
    )
    entry.add_to_hass(hass)

    with patch("custom_components.google_tv_streamer.connect_streamer", side_effect=exc):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_entry_closes_adb_when_first_refresh_fails(hass):
    """Test failed first refresh closes ADB connection and triggers SETUP_RETRY."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Living Room TV",
        data={CONF_HOST: "192.0.2.10", CONF_PORT: 5555},
        entry_id="test-entry-refresh-fail",
        unique_id="192.0.2.10",
    )
    entry.add_to_hass(hass)
    adb = Mock()
    adb.current_app.side_effect = TcpTimeoutException("timed out")

    with patch("custom_components.google_tv_streamer.connect_streamer", return_value=adb):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    adb.close.assert_called_once_with()


async def test_coordinator_raises_update_failed_and_recovers(hass):
    """Test coordinator converts ADB errors into UpdateFailed and recovers later."""
    from custom_components.google_tv_streamer.coordinator import (
        GoogleTVStreamerDataUpdateCoordinator,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Living Room TV",
        data={CONF_HOST: "192.0.2.10", CONF_PORT: 5555},
        entry_id="test-coord",
        unique_id="192.0.2.10",
    )
    entry.add_to_hass(hass)
    adb = Mock()
    adb.current_app.side_effect = TcpTimeoutException("timed out")
    coordinator = GoogleTVStreamerDataUpdateCoordinator(hass, adb, entry)

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()

    adb.current_app.side_effect = None
    adb.current_app.return_value = "com.netflix.ninja"
    adb.now_playing.return_value = None
    data = await coordinator._async_update_data()
    assert data["current_app"] == "com.netflix.ninja"
    assert data["now_playing"] is None
