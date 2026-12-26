"""The sign-in file opens in the user's default web browser on Linux (issue #350).

`xdg-open` picks the app for a local `.html` file by its `text/html` type, which can differ from
the default web browser. These tests fake the desktop tools and check which command is launched.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from chavanni.cli import start as start_cli

FILE_URI = "file:///tmp/Chavanni-sign-in-0123456789abcdef01234567.html"
HTTP_URI = "http://chavanni.localhost:8765/"


class FakeDesktop:
    """Stands in for the lookup tools and records every browser command that is launched."""

    def __init__(self, share: Path) -> None:
        self.share = share
        self.answers: dict[tuple[str, ...], str] = {}
        self.missing: set[str] = {"gtk-launch"}
        self.failing: set[str] = set()
        self.exit_codes: dict[tuple[str, ...], int] = {}
        self.launched: list[list[str]] = []

    def add_browser(self, desktop_id: str) -> Path:
        apps = self.share / "applications"
        apps.mkdir(parents=True, exist_ok=True)
        path = apps / desktop_id
        path.write_text("[Desktop Entry]\nType=Application\nName=Fake\nExec=fake %u\n")
        return path

    def run(self, cmd: list[str], **_kwargs: Any) -> Any:
        if cmd[0] in self.missing:
            raise FileNotFoundError(cmd[0])
        return SimpleNamespace(
            stdout=self.answers.get(tuple(cmd), ""), returncode=self.exit_codes.get(tuple(cmd), 0)
        )

    def which(self, name: str) -> str | None:
        return None if name in self.missing else f"/usr/bin/{name}"

    def launch(self, cmd: list[str], **_kwargs: Any) -> bool:
        self.launched.append(cmd)
        return cmd[0] not in self.failing


XDG_SETTINGS = ("xdg-settings", "get", "default-web-browser")
XDG_MIME_HTTPS = ("xdg-mime", "query", "default", "x-scheme-handler/https")
XDG_MIME_HTTP = ("xdg-mime", "query", "default", "x-scheme-handler/http")


@pytest.fixture
def desktop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeDesktop:
    fake = FakeDesktop(tmp_path / "share")
    monkeypatch.setattr(start_cli.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home-share"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(fake.share))
    monkeypatch.setattr(start_cli, "_EXTRA_APPLICATION_ROOTS", ())
    monkeypatch.setattr(start_cli.subprocess, "run", fake.run)
    monkeypatch.setattr(start_cli.shutil, "which", fake.which)
    monkeypatch.setattr(start_cli, "_launch_browser_cmd", fake.launch)
    return fake


def test_sign_in_file_opens_in_default_web_browser_not_html_handler(desktop: FakeDesktop) -> None:
    chrome = desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["gio", "launch", str(chrome), FILE_URI]]


def test_falls_back_to_scheme_handler_when_xdg_settings_is_missing(desktop: FakeDesktop) -> None:
    desktop.missing.add("xdg-settings")
    brave = desktop.add_browser("brave-browser.desktop")
    desktop.answers[XDG_MIME_HTTPS] = "brave-browser.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["gio", "launch", str(brave), FILE_URI]]


def test_falls_back_to_http_handler_when_https_is_unset(desktop: FakeDesktop) -> None:
    desktop.answers[XDG_SETTINGS] = "\n"
    brave = desktop.add_browser("brave-browser.desktop")
    desktop.answers[XDG_MIME_HTTP] = "brave-browser.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["gio", "launch", str(brave), FILE_URI]]


def test_finds_browser_in_the_user_applications_folder(
    desktop: FakeDesktop, tmp_path: Path
) -> None:
    desktop.answers[XDG_SETTINGS] = "my-browser.desktop\n"
    mine = tmp_path / "home-share" / "applications" / "my-browser.desktop"
    mine.parent.mkdir(parents=True)
    mine.write_text("[Desktop Entry]\nType=Application\nName=Mine\nExec=mine %u\n")

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["gio", "launch", str(mine), FILE_URI]]


def test_uses_gtk_launch_when_gio_is_missing(desktop: FakeDesktop) -> None:
    desktop.missing = {"gio"}
    desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["gtk-launch", "google-chrome.desktop", FILE_URI]]


@pytest.mark.parametrize(
    "unsafe_id",
    ["../evil.desktop", "/tmp/evil.desktop", "sub/dir.desktop", "-evil.desktop", "chrome", ".."],
)
def test_ignores_an_unsafe_desktop_id(desktop: FakeDesktop, unsafe_id: str) -> None:
    desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = f"{unsafe_id}\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["xdg-open", FILE_URI]]


def test_falls_back_to_xdg_open_when_the_desktop_file_is_not_installed(
    desktop: FakeDesktop,
) -> None:
    desktop.answers[XDG_SETTINGS] = "gone-browser.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["xdg-open", FILE_URI]]


def test_falls_back_to_xdg_open_when_no_lookup_tool_exists(desktop: FakeDesktop) -> None:
    desktop.missing = {"gtk-launch", "xdg-settings", "xdg-mime"}
    desktop.add_browser("google-chrome.desktop")

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["xdg-open", FILE_URI]]


def test_falls_back_to_xdg_open_when_the_lookup_times_out(
    desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hang(cmd: list[str], **_kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd, 2.0)

    monkeypatch.setattr(start_cli.subprocess, "run", hang)
    desktop.add_browser("google-chrome.desktop")

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["xdg-open", FILE_URI]]


def test_falls_back_to_xdg_open_when_the_browser_launch_fails(desktop: FakeDesktop) -> None:
    chrome = desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"
    desktop.failing = {"gio"}

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [
        ["gio", "launch", str(chrome), FILE_URI],
        ["xdg-open", FILE_URI],
    ]


def test_a_web_address_still_goes_straight_to_xdg_open(desktop: FakeDesktop) -> None:
    desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"

    assert start_cli.open_in_browser(HTTP_URI) is True

    assert desktop.launched == [["xdg-open", HTTP_URI]]


def test_a_path_is_opened_as_a_file_uri_in_the_default_browser(
    desktop: FakeDesktop, tmp_path: Path
) -> None:
    chrome = desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"
    handoff = tmp_path / "signin-abc.html"
    handoff.write_text("<!doctype html>")

    assert start_cli.open_in_browser(handoff) is True

    assert desktop.launched == [["gio", "launch", str(chrome), handoff.resolve().as_uri()]]


def test_skips_a_default_that_is_not_installed_and_tries_the_next_answer(
    desktop: FakeDesktop,
) -> None:
    desktop.answers[XDG_SETTINGS] = "firefox.desktop\n"  # named, but only a snap id is installed
    brave = desktop.add_browser("brave-browser.desktop")
    desktop.answers[XDG_MIME_HTTPS] = "brave-browser.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["gio", "launch", str(brave), FILE_URI]]


def test_ignores_an_answer_from_a_lookup_that_failed(desktop: FakeDesktop) -> None:
    desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"
    desktop.exit_codes[XDG_SETTINGS] = 4

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["xdg-open", FILE_URI]]


def test_ignores_relative_data_folders(
    desktop: FakeDesktop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    relative = tmp_path / "rel"
    (relative / "applications").mkdir(parents=True)
    (relative / "applications" / "google-chrome.desktop").write_text("[Desktop Entry]\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_DATA_DIRS", "rel")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["xdg-open", FILE_URI]]


def test_finds_a_snap_or_flatpak_browser_the_session_leaves_out_of_data_dirs(
    desktop: FakeDesktop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = tmp_path / "snapd-desktop"
    monkeypatch.setattr(start_cli, "_EXTRA_APPLICATION_ROOTS", (str(extra),))
    firefox = extra / "applications" / "firefox_firefox.desktop"
    firefox.parent.mkdir(parents=True)
    firefox.write_text("[Desktop Entry]\nType=Application\nName=Fake\nExec=fake %u\n")
    desktop.answers[XDG_SETTINGS] = "firefox_firefox.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["gio", "launch", str(firefox), FILE_URI]]


def test_skips_a_search_folder_that_cannot_be_read(
    desktop: FakeDesktop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    locked = tmp_path / "home-share"
    real_is_file = Path.is_file

    def is_file(path: Path) -> bool:
        if path.is_relative_to(locked):
            raise PermissionError(13, "Permission denied", str(path))
        return real_is_file(path)

    monkeypatch.setattr(Path, "is_file", is_file)
    chrome = desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [["gio", "launch", str(chrome), FILE_URI]]


@pytest.mark.parametrize("raises", [False, True], ids=["exits-nonzero", "raises-oserror"])
def test_tries_gtk_launch_when_gio_launch_fails(
    desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch, raises: bool
) -> None:
    desktop.missing = set()
    desktop.failing = {"gio"}
    chrome = desktop.add_browser("google-chrome.desktop")
    desktop.answers[XDG_SETTINGS] = "google-chrome.desktop\n"

    def launch(cmd: list[str], **_kwargs: Any) -> bool:
        ok = desktop.launch(cmd)
        if raises and not ok:
            raise PermissionError(13, "Permission denied", cmd[0])
        return ok

    monkeypatch.setattr(start_cli, "_launch_browser_cmd", launch)

    assert start_cli.open_in_browser(FILE_URI) is True

    assert desktop.launched == [
        ["gio", "launch", str(chrome), FILE_URI],
        ["gtk-launch", "google-chrome.desktop", FILE_URI],
    ]
