"""Configuration parsing and the safety rules that refuse to start."""

from __future__ import annotations

import pytest

from tgbridge.config import ConfigError, Settings, is_loopback, parse_env_file, read_env


class TestEnvParsing:
    def test_plain_values(self):
        assert parse_env_file("A=1\nB=two\n") == {"A": "1", "B": "two"}

    def test_comments_and_blank_lines(self):
        text = "# top\n\nA=1\n   \n# another\nB=2\n"
        assert parse_env_file(text) == {"A": "1", "B": "2"}

    def test_export_prefix_and_spaces(self):
        assert parse_env_file("export A = 1\n") == {"A": "1"}

    def test_double_quotes_understand_escapes(self):
        assert parse_env_file('A="line1\\nline2"\n') == {"A": "line1\nline2"}

    def test_single_quotes_are_literal(self):
        assert parse_env_file("A='x\\ny'\n") == {"A": "x\\ny"}

    def test_trailing_comment_needs_whitespace(self):
        assert parse_env_file("A=value # note\nB=abc#def\n") == {"A": "value", "B": "abc#def"}

    def test_lines_without_equals_are_ignored(self):
        assert parse_env_file("nonsense\nA=1\n") == {"A": "1"}

    def test_quoted_value_keeps_hash(self):
        assert parse_env_file('A="a#b"\n') == {"A": "a#b"}

    def test_read_env_lets_the_environment_win(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("TG_API_ID=1\nTG_PHONE=+100\n")
        monkeypatch.setenv("TG_API_ID", "999")
        values = read_env(env_file)
        assert values["TG_API_ID"] == "999"
        assert values["TG_PHONE"] == "+100"


class TestSettings:
    def test_from_env_builds_settings(self):
        env = {
            "TG_API_ID": "42",
            "TG_API_HASH": "0123456789abcdef0123456789abcdef",
            "TG_PHONE": "+201234567890",
            "PORT": "9000",
            "ALLOWED_HOSTS": "phone.lan, 192.168.1.5",
        }
        settings = Settings.from_env(env)
        assert settings.api_id == 42
        assert settings.port == 9000
        assert settings.extra_hosts == ("phone.lan", "192.168.1.5")

    def test_bad_port_is_reported(self):
        with pytest.raises(ConfigError):
            Settings.from_env({"TG_API_ID": "1", "PORT": "not-a-port"})

    def test_missing_api_id_is_refused(self):
        with pytest.raises(ConfigError, match="TG_API_ID"):
            Settings.from_env({}).validate()

    def test_short_api_hash_is_refused(self):
        settings = Settings.from_env({"TG_API_ID": "1", "TG_API_HASH": "short"})
        with pytest.raises(ConfigError, match="TG_API_HASH"):
            settings.validate()

    def test_bad_prompt_mode_is_refused(self, settings):
        with pytest.raises(ConfigError, match="PROMPT_MODE"):
            settings.replace(prompt_mode="clever").validate()

    def test_first_reply_timeout_cannot_exceed_total(self, settings):
        with pytest.raises(ConfigError, match="FIRST_REPLY_TIMEOUT"):
            settings.replace(first_reply_timeout=300.0, total_timeout=100.0).validate()

    def test_demo_mode_needs_no_credentials(self):
        Settings(demo=True).validate()

    def test_public_host_requires_a_token(self, settings):
        with pytest.raises(ConfigError, match="TG_TOKEN"):
            settings.replace(host="0.0.0.0").validate()

    def test_public_host_requires_a_long_token(self, settings):
        with pytest.raises(ConfigError, match="at least"):
            settings.replace(host="192.168.1.5", token="short").validate()

    def test_public_host_with_long_token_is_allowed(self, settings):
        settings.replace(host="192.168.1.5", token="x" * 24).validate()

    def test_loopback_detection(self):
        assert is_loopback("127.0.0.1")
        assert is_loopback("localhost")
        assert is_loopback("::1")
        assert not is_loopback("0.0.0.0")
        assert not is_loopback("192.168.1.5")

    def test_allowed_hosts_include_bind_host_and_extras(self, settings):
        hosts = settings.replace(extra_hosts=("phone.lan",)).allowed_hosts
        assert {"127.0.0.1", "localhost", "::1", "phone.lan"} <= hosts

    def test_secrets_never_appear_in_repr_or_summary(self, settings):
        settings = settings.replace(token="supersecrettokenvalue")
        rendered = repr(settings) + str(settings.public_summary())
        assert settings.api_hash not in rendered
        assert "supersecrettokenvalue" not in rendered
        assert settings.phone not in rendered
