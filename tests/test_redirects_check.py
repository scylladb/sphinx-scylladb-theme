import pytest
import yaml

from sphinx_scylladb_theme.cli.redirects_check import (
    check_live,
    main,
    read_base_url,
    target_is_live,
)

# -- read_base_url ----------------------------------------------------------


def test_read_base_url_from_conf(tmp_path):
    (tmp_path / "conf.py").write_text('html_baseurl = "https://docs.example.com/"\n')
    assert read_base_url(tmp_path) == "https://docs.example.com"


def test_read_base_url_missing_raises(tmp_path):
    (tmp_path / "conf.py").write_text("")
    with pytest.raises(ValueError, match="html_baseurl is not set"):
        read_base_url(tmp_path)


# -- CLI plumbing -----------------------------------------------------------


def test_main_missing_yaml(tmp_path, capsys):
    rc = main(
        [
            "--yaml",
            str(tmp_path / "missing.yaml"),
            "--stable-base-url",
            "https://x",
        ]
    )
    assert rc == 2
    assert "not found" in capsys.readouterr().err


def test_main_conf_missing_conf_py(tmp_path, capsys):
    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text("")
    rc = main(["--yaml", str(yaml_path), "--conf", str(tmp_path)])
    assert rc == 2
    assert "conf.py not found" in capsys.readouterr().err


def test_main_conf_and_stable_are_mutually_exclusive(tmp_path):
    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text("")
    with pytest.raises(SystemExit):
        main(
            [
                "--yaml",
                str(yaml_path),
                "--conf",
                str(tmp_path),
                "--stable-base-url",
                "https://example.com",
            ]
        )


def test_main_requires_a_mode(tmp_path):
    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text("")
    with pytest.raises(SystemExit):
        main(["--yaml", str(yaml_path)])


# -- target_is_live / check_live -------------------------------------------


class FakeHTTP:
    """Records requested URLs and returns a scripted status per URL."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        return self.responses.get(url)


def test_target_is_live_2xx_true():
    http = FakeHTTP({"https://x/stable/foo.html": 200})
    assert target_is_live("https://x", "/stable/foo.html", http_head=http) is True


def test_target_is_live_404_false():
    http = FakeHTTP({"https://x/stable/gone.html": 404})
    assert target_is_live("https://x", "/stable/gone.html", http_head=http) is False


def test_target_is_live_network_error_none(retry_delays):
    http = FakeHTTP({"https://x/stable/foo.html": None})
    assert target_is_live("https://x", "/stable/foo.html", http_head=http) is None
    assert len(http.calls) == 1
    assert retry_delays == []


def test_target_is_live_external_url_skipped():
    http = FakeHTTP({})
    assert target_is_live("https://x", "https://other/", http_head=http) is True
    assert http.calls == []


def test_target_is_live_strips_trailing_slash_on_base():
    http = FakeHTTP({"https://x/stable/foo.html": 200})
    target_is_live("https://x/", "/stable/foo.html", http_head=http)
    assert http.calls == ["https://x/stable/foo.html"]


def test_check_live_only_checks_stable_prefix(tmp_path):
    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text(
        yaml.safe_dump(
            {
                "/stable/a.html": "/stable/live.html",  # /stable/, 200 -> ok
                "/stable/b.html": "/stable/dead.html",  # /stable/, 404 -> fail
                "/1.7/c.html": "/1.7/anything.html",  # not /stable/ -> skip
                "/stable/d.html": "https://external/",  # external -> skip
            }
        )
    )
    http = FakeHTTP(
        {
            "https://x/stable/live.html": 200,
            "https://x/stable/dead.html": 404,
        }
    )
    missing = check_live(yaml_path, "https://x", http_head=http)
    assert missing == [("/stable/b.html", "/stable/dead.html")]
    assert "https://x/1.7/anything.html" not in http.calls


def test_check_live_network_error_is_skipped(tmp_path):
    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text(yaml.safe_dump({"/stable/a.html": "/stable/x.html"}))
    http = FakeHTTP({"https://x/stable/x.html": None})  # network error
    assert check_live(yaml_path, "https://x", http_head=http) == []


def test_check_live_custom_prefix(tmp_path):
    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text(
        yaml.safe_dump(
            {
                "/latest/a.html": "/latest/dead.html",
                "/stable/b.html": "/stable/dead.html",  # ignored under prefix=latest
            }
        )
    )
    http = FakeHTTP({"https://x/latest/dead.html": 404})
    missing = check_live(yaml_path, "https://x", prefix="latest", http_head=http)
    assert missing == [("/latest/a.html", "/latest/dead.html")]


def test_check_live_empty_yaml(tmp_path):
    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text("")
    assert check_live(yaml_path, "https://x", http_head=FakeHTTP({})) == []


@pytest.fixture(autouse=True)
def retry_delays(monkeypatch):
    delays = []
    monkeypatch.setattr("time.sleep", delays.append)
    return delays


@pytest.mark.parametrize("status", [403, 429, 500, 502, 503, 301])
def test_uncertain_target_retries_then_skips(status, retry_delays):
    http = FakeHTTP({"https://x/stable/foo.html": status})
    assert target_is_live("https://x", "/stable/foo.html", http_head=http) is None
    assert http.calls == ["https://x/stable/foo.html"] * 3
    assert retry_delays == [1, 2]


@pytest.mark.parametrize("statuses", [[503, 200], [429, 503, 204]])
def test_target_recovers_after_retry(statuses, retry_delays):
    responses = iter(statuses)
    calls = []

    def head(url):
        calls.append(url)
        return next(responses)

    assert target_is_live("https://x", "/stable/foo.html", http_head=head) is True
    assert len(calls) == len(statuses)
    assert retry_delays == [1, 2][: len(statuses) - 1]


@pytest.mark.parametrize("status", [404, 410])
def test_missing_target_retries_then_fails(status, retry_delays):
    http = FakeHTTP({"https://x/stable/foo.html": status})
    assert target_is_live("https://x", "/stable/foo.html", http_head=http) is False
    assert http.calls == ["https://x/stable/foo.html"] * 3
    assert retry_delays == [1, 2]


@pytest.mark.parametrize("statuses", [[404, 200], [410, 204]])
def test_brief_missing_response_recovers(statuses, retry_delays):
    responses = iter(statuses)
    assert (
        target_is_live(
            "https://x", "/stable/foo.html", http_head=lambda url: next(responses)
        )
        is True
    )
    assert retry_delays == [1]


@pytest.mark.parametrize("status", [403, 429, 503, None])
def test_cli_warns_and_does_not_claim_skipped_targets_are_live(
    tmp_path, monkeypatch, capsys, status, retry_delays
):
    from sphinx_scylladb_theme.cli import redirects_check

    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text("/old: /stable/uncertain.html\n/live: /stable/live.html\n")
    http = FakeHTTP(
        {"https://x/stable/uncertain.html": status, "https://x/stable/live.html": 200}
    )
    monkeypatch.setattr(redirects_check, "_default_http_head", http)
    assert main(["--yaml", str(yaml_path), "--stable-base-url", "https://x"]) == 0
    output = capsys.readouterr()
    assert "warning:" in output.err
    assert "/stable/uncertain.html" in output.err
    assert (f"HTTP {status}" if status is not None else "network error") in output.err
    assert ("3 attempts" if status is not None else "1 attempt") in output.err
    assert "1 target(s) skipped" in output.out
    assert "all /stable/ redirect target(s) return 2xx" not in output.out


@pytest.mark.parametrize("status", [404, 410])
def test_cli_missing_target_reports_http_status(tmp_path, monkeypatch, capsys, status):
    from sphinx_scylladb_theme.cli import redirects_check

    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text("/old: /stable/gone.html\n")
    monkeypatch.setattr(
        redirects_check,
        "_default_http_head",
        FakeHTTP({"https://x/stable/gone.html": status}),
    )
    assert main(["--yaml", str(yaml_path), "--stable-base-url", "https://x"]) == 1
    output = capsys.readouterr()
    assert f"HTTP {status} after 3 attempts" in output.err
    assert "/stable/gone.html" in output.err
    assert not output.out


def test_cli_recovered_target_reports_success(tmp_path, monkeypatch, capsys):
    from sphinx_scylladb_theme.cli import redirects_check

    yaml_path = tmp_path / "redirects.yaml"
    yaml_path.write_text("/old: /stable/live.html\n")
    statuses = iter([503, 200])
    monkeypatch.setattr(
        redirects_check, "_default_http_head", lambda url: next(statuses)
    )
    assert main(["--yaml", str(yaml_path), "--stable-base-url", "https://x"]) == 0
    output = capsys.readouterr()
    assert "return 2xx" in output.out
    assert not output.err


@pytest.mark.parametrize(
    ("statuses", "expected", "delays"),
    [
        ([503, 404, 404], False, [1, 2]),
        ([503, 410, 410], False, [1, 2]),
        ([503, None], None, [1]),
    ],
)
def test_retry_stops_on_missing_or_network_error(
    statuses, expected, delays, retry_delays
):
    responses = iter(statuses)
    assert (
        target_is_live(
            "https://x", "/stable/foo.html", http_head=lambda url: next(responses)
        )
        is expected
    )
    assert retry_delays == delays


@pytest.mark.parametrize("error_type", [TimeoutError, ConnectionError])
def test_network_exception_is_skipped_without_retry(
    monkeypatch, retry_delays, error_type
):
    calls = []

    def fail(request, timeout):
        calls.append(request.full_url)
        raise error_type("network unavailable")

    monkeypatch.setattr("urllib.request.urlopen", fail)
    assert target_is_live("https://x", "/stable/foo.html") is None
    assert calls == ["https://x/stable/foo.html"]
    assert retry_delays == []
