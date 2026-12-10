"""Tests for the Google TV Streamer config flow."""

from __future__ import annotations

from unittest.mock import Mock, patch

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.helpers.storage import STORAGE_DIR
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.google_tv_streamer.const import ADB_KEY_FILENAME, DOMAIN


async def test_user_step_creates_entry(hass):
    """Test a user flow creates a config entry after validation."""
    adb = Mock()
    expected_keypath = hass.config.path(STORAGE_DIR, ADB_KEY_FILENAME)
    with patch(
        "custom_components.google_tv_streamer.config_flow.connect_streamer",
        return_value=adb,
    ) as connect, patch("custom_components.google_tv_streamer.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
            data={CONF_HOST: "192.0.2.10", CONF_PORT: 5555, CONF_NAME: "Living Room TV"},
        )

        await hass.async_block_till_done()

    assert result["type"] == "create_entry"
    assert result["title"] == "Living Room TV"
    assert result["data"] == {CONF_HOST: "192.0.2.10", CONF_PORT: 5555}
    connect.assert_called_once_with("192.0.2.10", 5555, keypath=expected_keypath)
    adb.close.assert_called_once_with()


async def test_user_step_duplicate_host_aborts(hass):
    """Test a user flow aborts when the host is already configured."""
    MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.0.2.10", CONF_PORT: 5555},
        unique_id="192.0.2.10",
    ).add_to_hass(hass)

    with patch("custom_components.google_tv_streamer.config_flow.connect_streamer") as connect:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
            data={CONF_HOST: "192.0.2.10", CONF_PORT: 5555},
        )

    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"
    connect.assert_not_called()


async def test_user_step_connect_failure_shows_form(hass):
    """Test a user flow shows a form error when validation fails."""
    expected_keypath = hass.config.path(STORAGE_DIR, ADB_KEY_FILENAME)
    with patch(
        "custom_components.google_tv_streamer.config_flow.connect_streamer",
        side_effect=OSError("refused"),
    ) as connect:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
            data={CONF_HOST: "192.0.2.10", CONF_PORT: 5555},
        )

    assert result["type"] == "form"
    assert result["errors"]["base"] == "cannot_connect"
    connect.assert_called_once_with("192.0.2.10", 5555, keypath=expected_keypath)
