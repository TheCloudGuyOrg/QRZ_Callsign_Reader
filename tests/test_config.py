import tomllib
from datetime import timedelta
from pathlib import Path

import pytest

from callsign_reader.config import Config, ConfigError, config_from_dict, dump_config, load_config


def write(tmp_path, text):
    p = tmp_path / "config.toml"
    p.write_text(text)
    return p


def test_defaults(tmp_path):
    cfg = load_config(write(tmp_path, 'own_calls = ["N0CALL"]\nradio_utc_offset_hours = -7\n'))
    assert cfg.aws_region == "us-east-1"
    assert cfg.transcribe_concurrency == 5
    assert cfg.match_window_seconds == 120
    assert cfg.session_gap_seconds == 300
    assert cfg.session_gap == timedelta(seconds=300)
    assert cfg.utc_offset == timedelta(hours=-7)
    assert cfg.logs_dir == tmp_path.resolve() / "QRZ_Logs"


def test_missing_offset_names_setting(tmp_path):
    with pytest.raises(ConfigError, match="radio_utc_offset_hours") as e:
        load_config(write(tmp_path, 'own_calls = ["N0CALL"]\n'))
    assert e.value.setting == "radio_utc_offset_hours"


@pytest.mark.parametrize("key,value", [
    ("radio_utc_offset_hours", '"x"'), ("radio_utc_offset_hours", "99"),
    ("match_window_seconds", "0"), ("session_gap_seconds", "0"), ("transcribe_concurrency", "true"),
    ("aws_region", '""'), ("own_calls", '"N0CALL"'), ("logs_dir", "5"),
])
def test_invalid_values_name_setting(key, value):
    data = {"radio_utc_offset_hours": -7, "own_calls": ["N0CALL"]}
    data.update(tomllib.loads(f"{key} = {value}"))
    with pytest.raises(ConfigError, match=key):
        config_from_dict(data)


def test_own_calls_required_and_non_empty():
    for data in ({"radio_utc_offset_hours": -7},
                 {"radio_utc_offset_hours": -7, "own_calls": []}):
        with pytest.raises(ConfigError, match="own_calls"):
            config_from_dict(data)


def test_bad_toml_and_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="config file"):
        load_config(write(tmp_path, "this is = = bad"))
    with pytest.raises(ConfigError, match="config file"):
        load_config(tmp_path / "nope.toml")


def test_round_trip(tmp_path):
    cfg = Config(
        radio_utc_offset_hours=-6.5, own_calls=("N0CALL", "W1AW"), match_window_seconds=90,
        recordings_dir=Path("/a/v"), voicetx_dir=Path("/a/t"), logs_dir=Path("/a/l"),
        channel_list=Path("/a/c.csv"), aws_profile="p", aws_region="us-west-2",
        transcribe_concurrency=3, qrz_keychain_service="svc", session_gap_seconds=45,
    )
    assert load_config(write(tmp_path, dump_config(cfg))) == cfg
