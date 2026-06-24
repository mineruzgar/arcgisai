"""Kayıtlı yayın config API yardımcıları."""

from registered_publish_manager import get_registered_publish_config_payload


def test_registered_publish_config_payload_keys():
    payload = get_registered_publish_config_payload()
    assert "mode" in payload
    assert "datastore_name" in payload
    assert "datastore_path" in payload
    assert "enabled" in payload
