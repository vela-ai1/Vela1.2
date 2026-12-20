"""Offline self-tests (python -m vela --self-test). No GUI or network needed."""

from __future__ import annotations

import json
import tempfile
import traceback
from pathlib import Path

from . import __version__
from . import secrets as secret_store


def _check(name: str, fn) -> tuple[bool, str]:
    try:
        fn()
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


# ----------------------------------------------------------------------- tests

def test_dpapi() -> None:
    token = secret_store.protect("sk-vela-secret-123")
    assert token and token.startswith("dpapi:"), "protect() did not return a dpapi token"
    assert "sk-vela" not in token
    assert secret_store.unprotect(token) == "sk-vela-secret-123"
    assert secret_store.unprotect(secret_store.protect("")) == ""
    assert secret_store.protect("üñîçødé 🔑")


def test_config_roundtrip() -> None:
    import vela.config as config_mod

    original = config_mod.config_path
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "config.json"
        config_mod.config_path = lambda: target  # type: ignore[assignment]
        try:
            c = config_mod.Config.load()
            assert c.get("ui", "hotkey") == "Ctrl+Space"
            c.set("model", "provider", "gemini")
            c.set("model", "base_url", "https://example.test/v1")
            c.set("model", "model", "gemini-2.5-flash")
            c.set_api_key("gemini-key-123")
            c.set_api_key("openai-key-456", "openai")
            c.set("safety", "ask_risky", False)
            c.save()
            raw = target.read_text(encoding="utf-8")
            assert "gemini-key-123" not in raw, "API key leaked to config.json!"
            assert "openai-key-456" not in raw, "API key leaked to config.json!"
            d = config_mod.Config.load()
            assert d.provider_key() == "gemini"
            assert d.api_key() == "gemini-key-123"
            assert d.api_key("openai") == "openai-key-456"
            assert d.stored_api_key("nvidia") == ""
            assert d.get("safety", "ask_risky") is False
            assert d.is_model_ready()
            # switching provider uses that provider's saved key
            d.set("model", "provider", "openai")
            assert d.api_key() == "openai-key-456"
            assert d.api_key("gemini") == "gemini-key-123"

            # legacy single-key configs migrate to the active provider
            legacy = config_mod.Config({
                "model": {
                    "provider": "openai",
                    "api_key_enc": secret_store.protect("legacy-openai-key"),
                }
            })
            assert legacy.api_key() == "legacy-openai-key"
            # Existing configs get bundled offline voice turned on once.
            assert legacy.get("voice", "enabled") is True
            assert legacy.get("voice", "speak") is True
            assert legacy.data.get("schema") == config_mod.SCHEMA_VERSION
            # A user who later switches voice off keeps it off.
            opted_out = config_mod.Config({
                "schema": config_mod.SCHEMA_VERSION,
                "voice": {"enabled": False, "speak": False},
            })
            assert opted_out.get("voice", "enabled") is False
            assert opted_out.get("voice", "speak") is False
            legacy.set("model", "provider", "nvidia")
            assert legacy.stored_api_key() == ""
            legacy.set_api_key("nvapi-legacy-789")
            assert legacy.api_key() == "nvapi-legacy-789"
            legacy.set("model", "provider", "openai")
            assert legacy.api_key() == "legacy-openai-key"
            legacy.set_api_key("", "nvidia")
            assert legacy.stored_api_key("nvidia") == ""

            # A legacy key used with another provider's URL moves to that provider.
            by_url = config_mod.Config({
                "model": {
                    "provider": "openai",
                    "base_url": "https://integrate.api.nvidia.com/v1/",
                    "api_key_enc": secret_store.protect("nvapi-legacy-url"),
                }
            })
            assert by_url.stored_api_key("nvidia") == "nvapi-legacy-url"
            assert by_url.stored_api_key("openai") == ""
            assert by_url.get("model", "provider") == "nvidia"
            assert by_url.get("model", "base_url") == "https://integrate.api.nvidia.com/v1"
            assert by_url.get("model", "model") == "minimaxai/minimax-m3.1-flash"
            assert by_url.api_key() == "nvapi-legacy-url"
            assert by_url.is_model_ready()

            # A custom model already aimed at that endpoint is kept.
            custom = config_mod.Config({
                "model": {
                    "provider": "openai",
                    "base_url": "https://integrate.api.nvidia.com/v1",
                    "model": "qwen/qwen4-35b-a3b",
                    "api_key_enc": secret_store.protect("nvapi-keep-model"),
                }
            })
            assert custom.get("model", "provider") == "nvidia"
            assert custom.get("model", "model") == "qwen/qwen4-35b-a3b"

            # Loading a legacy file migrates and rewrites it automatically.
            target.write_text(json.dumps({
                "model": {
                    "provider": "openai",
                    "base_url": "https://integrate.api.nvidia.com/v1/",
                    "api_key_enc": secret_store.protect("nvapi-legacy-disk"),
                }
            }), encoding="utf-8")
            loaded = config_mod.Config.load()
            rewritten = target.read_text(encoding="utf-8")
            on_disk = json.loads(rewritten)
            assert "api_key_enc" not in on_disk["model"]
            assert loaded.provider_key() == "nvidia"
            assert loaded.api_key() == "nvapi-legacy-disk"
            assert loaded.get("model", "model") == "minimaxai/minimax-m3.1-flash"
            assert "nvidia" in on_disk["model"]["api_keys"]
            assert "nvapi-legacy-disk" not in rewritten

            # corrupt file recovers
            target.write_text("{not json", encoding="utf-8")
            e = config_mod.Config.load()
            assert e.get("ui", "hotkey") == "Ctrl+Space"
        finally:
            config_mod.config_path = original  # type: ignore[assignment]


def test_paths_resolution() -> None:
    from . import paths

    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / "Local"
        roaming = Path(tmp) / "Roaming"
        family = "Example.Publisher_abc"
        (local / "Packages" / family).mkdir(parents=True)
        expected = local / "Packages" / family / "LocalCache" / "Roaming" / "Vela"
        assert paths._resolve_app_dir(str(roaming), str(local), family) == expected
        assert paths._resolve_app_dir(str(roaming), str(local), "") == roaming / "Vela"
        assert paths._resolve_app_dir(str(roaming), str(local), "Missing_xyz") == roaming / "Vela"
        assert paths._resolve_app_dir(str(roaming), "", family) == roaming / "Vela"

    # At runtime the log path must be the real, Explorer-visible location.
    log_file = paths.log_path()
    assert log_file.is_absolute()
    assert paths.LOG_DIR.is_dir()
    assert log_file.parent == paths.LOG_DIR


def test_provider_registry() -> None:
    from . import config as config_mod
    from .api.providers import PROVIDERS

    assert config_mod.PROVIDERS is PROVIDERS
    nvidia = PROVIDERS["nvidia"]
    assert nvidia["base"] == "https://integrate.api.nvidia.com/v1"
    assert nvidia["env"] == "NVIDIA_API_KEY"
    assert nvidia["needs_key"] is True and nvidia["vision"] is True
    assert nvidia["model"] in nvidia["models"]
    assert len(nvidia["models"]) >= 4
    for key, info in PROVIDERS.items():
        assert key and info["label"], key
        for field in ("base", "model", "needs_key", "env", "models"):
            assert field in info, (key, field)
    # The Settings provider dropdown and NVIDIA default line up.
    from .config import Config

    cfg = Config()
    cfg.set("model", "provider", "nvidia")
    assert cfg.provider()["label"] == nvidia["label"]
    assert cfg.provider()["base"] == nvidia["base"]


def test_instant_commands() -> None:
    from .core import commands
    from .winapi import input as win_input

    def one(text: str) -> dict:
        inst = commands.parse_instant(text)
        assert inst is not None, f"no instant match for {text!r}"
        assert len(inst.actions) == 1, f"{text!r} -> {inst.actions}"
        return inst.actions[0]

    assert one("open notepad") == {"type": "open", "target": "notepad"}
    assert one("Open Chrome.")["target"].lower() == "chrome"
    shot = one("take a screenshot")
    assert shot["type"] == "screenshot"
    typed = one("type Hello, world! and more")
    assert typed == {"type": "type", "text": "Hello, world! and more"}
    typed2 = one('type "quoted text"')
    assert typed2["text"] == "quoted text"
    key = one("press ctrl+shift+t")
    assert key == {"type": "key", "keys": "ctrl+shift+t"}
    assert one("press enter")["keys"] == "enter"
    assert one("copy")["keys"] == "ctrl+c"
    assert one("lock")["keys"] == "win+l"
    assert one("scroll down")["amount"] == -5
    assert one("scroll up a bit")["amount"] == 2
    assert one("scroll down 12")["amount"] == -12
    assert one("double click") == {"type": "click", "button": "left", "count": 2}
    assert one("right click") == {"type": "click", "button": "right"}
    vol = one("volume up 3")
    assert vol["keys"] == "volumeup" and vol["repeat"] == 3
    mute = one("mute")
    assert mute["keys"] == "volumemute"

    # close app / window shortcuts
    assert one("close notepad") == {"type": "close_app", "target": "notepad"}
    assert one("quit calculator") == {"type": "close_app", "target": "calculator"}
    assert one("close file explorer")["target"] == "file explorer"
    assert one("close tab")["keys"] == "ctrl+w"
    assert one("close window")["keys"] == "alt+f4"
    assert one("open c drive")["target"] == "c drive"

    # whole-system find / search commands
    assert one("find budget") == {"type": "find", "query": "budget"}
    assert one("find the budget report") == {"type": "find", "query": "budget report"}
    assert one("locate report.pdf") == {"type": "find", "query": "report.pdf"}
    assert one("search files for budget") == {"type": "find", "query": "budget"}
    assert one("search my computer for budget") == {"type": "find", "query": "budget"}
    assert one("search the web for cats")["target"].startswith("https://www.google.com/search")
    assert one("find")["keys"] == "ctrl+f"

    # sequences
    inst = commands.parse_instant("open chrome and search for cute cats")
    assert inst is not None and len(inst.actions) == 2
    assert inst.actions[0]["type"] == "open"
    assert inst.actions[1]["target"] == "https://www.google.com/search?q=cute+cats"
    inst2 = commands.parse_instant("open notepad then type hello there")
    assert inst2 is not None and inst2.actions[1] == {"type": "type", "text": "hello there"}
    inst3 = commands.parse_instant("please, open calculator")
    assert inst3 is not None and inst3.actions[0]["target"] == "calculator"

    # help
    help_inst = commands.parse_instant("help")
    assert help_inst is not None and help_inst.reply and not help_inst.actions

    # not instant → goes to the model
    for text in ("do something smart", "summarize my screen", "reply to my boss", "", "click the blue button", "close"):
        assert commands.parse_instant(text) is None, f"{text!r} should not be instant"

    # key parsing sanity
    mods, vk, _ = win_input.parse_combo("ctrl+shift+t")
    assert mods == [0xA2, 0xA0] and vk == 0x54
    mods, vk, _ = win_input.parse_combo("ctrl + s")
    assert mods == [0xA2] and vk == 0x53
    mods, vk, _ = win_input.parse_combo("ctrl+space")
    assert mods == [0xA2] and vk == 0x20
    mods2, vk2, _ = win_input.parse_combo("enter")
    assert mods2 == [] and vk2 == 0x0D
    try:
        win_input.parse_combo("")
    except ValueError:
        pass
    else:
        raise AssertionError("empty combo should fail")


def test_command_suggestions() -> None:
    from .core import commands

    top = commands.suggest_commands("open n")
    assert top and top[0] == "open notepad", top
    assert "open chrome" in commands.suggest_commands("chr")
    assert "close file explorer" in commands.suggest_commands("close f")
    assert commands.suggest_commands("open chrome") == []
    assert commands.suggest_commands("search for cats") == []
    assert commands.suggest_commands("type hello") == []
    assert commands.suggest_commands("") == []
    assert commands.suggest_commands("zzqx") == []
    assert len(commands.suggest_commands("o", limit=4)) == 4
    assert commands.suggest_commands("typ") == ["type "]
    assert "search for " in commands.suggest_commands("sea")
    # Every non-template suggestion must actually work as an instant command.
    for cmd in commands.SUGGESTION_COMMANDS:
        if cmd.endswith(" "):
            continue
        assert commands.parse_instant(cmd) is not None, cmd
    for template in ("type ", "search for "):
        assert commands.parse_instant(template + "hello") is not None, template
    # Template completions are labelled with an ellipsis for the UI.
    suggestions = commands.suggest_all("sea", limit=4)
    assert suggestions and suggestions[0].template and suggestions[0].value == "search for "
    assert suggestions[0].label == "search for …"


def test_system_index_search_and_open() -> None:
    import time

    from .core import actions, commands, indexer
    from .winapi import apps

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        docs = root / "Documents"
        projects = docs / "Projects"
        desktop = root / "Desktop"
        projects.mkdir(parents=True)
        desktop.mkdir()
        budget = docs / "budget_2026.xlsx"
        budget.write_text("x", encoding="utf-8")
        notes = desktop / "Note Pad Notes.txt"
        notes.write_text("x", encoding="utf-8")
        report_a = docs / "report.pdf"
        report_b = desktop / "report.pdf"
        report_a.write_text("a", encoding="utf-8")
        report_b.write_text("b", encoding="utf-8")
        receipt = docs / "receipt.pdf"
        receipt.write_text("r", encoding="utf-8")
        noise = root / "node_modules" / "hidden_dependency.js"
        noise.parent.mkdir()
        noise.write_text("x", encoding="utf-8")
        (root / ".git").mkdir()
        (root / ".git" / "config").write_text("x", encoding="utf-8")

        entries, partial = indexer.build_index(
            roots=[root], include_apps=False, include_shell=False, include_drives=False
        )
        assert not partial
        names = {e.name for e in entries}
        assert "budget_2026.xlsx" in names, names
        assert "Projects" in names, names
        assert "hidden_dependency.js" not in names, "node_modules should be skipped"
        assert "config" not in names, ".git should be skipped"

        idx = indexer.SystemIndex(root / "index.json")
        idx.publish(entries, built=time.time(), truncated=False, persist=True)
        # Persistence round-trip.
        idx2 = indexer.SystemIndex(root / "index.json")
        assert idx2.entry_count == len(entries)
        assert [e.name for e in idx2.search("budget", limit=3)] == ["budget_2026.xlsx"]
        assert idx2.search("proj", limit=3)[0].name == "Projects"
        assert idx2.search("note pad", limit=3)[0].name == "Note Pad Notes.txt"
        # Same-named files in different folders are both kept.
        reports = idx2.search("report", limit=5)
        assert {e.path for e in reports} == {str(report_a), str(report_b)}, reports
        # Small typos still find the file.
        assert idx2.search("reciept", limit=3)[0].name == "receipt.pdf"

        old_index = indexer.INDEX
        try:
            indexer.INDEX = idx2
            # Resolve by file/folder name through the system index.
            assert apps.resolve("budget_2026") == str(budget)
            assert apps.resolve("the file budget_2026") == str(budget)
            assert apps.resolve("note pad notes") == str(notes)
            assert apps.resolve("projects folder") == str(projects)
            # Spoken "open …" only auto-runs known apps (not index guesses).
            try:
                apps.resolve("budget_2026", use_index=False)
            except apps.OpenError:
                pass
            else:
                raise AssertionError("use_index=False must not fall back to the index")
            # Weak fuzzy guesses should not be considered a confident spoken match.
            try:
                apps.resolve("budget something else entirely", min_index_score=760.0)
            except apps.OpenError:
                pass
            else:
                raise AssertionError("weak match should not resolve confidently")

            # Find action reports matches without opening anything.
            ok, msg = actions.execute_action({"type": "find", "query": "budget"}, (0, 0, 100, 100))
            assert ok and "budget_2026.xlsx" in msg, msg
            ok, msg = actions.execute_action({"type": "find", "query": "zzzznotfound"}, (0, 0, 100, 100))
            assert not ok and "couldn't find" in msg, msg

            # Suggestions contain indexed files/folders with labels + hints.
            sug = commands.suggest_all("bud", limit=4)
            assert any(s.label == "Open budget_2026.xlsx" and "File" in s.hint for s in sug), sug
            sug = commands.suggest_all("find report", limit=5)
            report_rows = [s for s in sug if s.label == "Open report.pdf"]
            assert len(report_rows) == 2, sug
            assert len({s.hint for s in report_rows}) == 2, report_rows
            # Partial command keywords don't pull in unrelated index rows.
            assert all(not s.label.startswith("Open ") for s in commands.suggest_all("open", limit=4))
        finally:
            indexer.INDEX = old_index
        # A missing cache file loads cleanly as empty.
        empty = indexer.SystemIndex(root / "does_not_exist.json")
        assert empty.entry_count == 0 and empty.search("budget") == []


def test_keymap_invalid() -> None:
    from .winapi import input as win_input

    for bad in ("", "ctrl+", "+a", "ctrl++a", "nonsense+key", "hyper+a"):
        try:
            win_input.parse_combo(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} should be rejected")


def test_hotkey_parse() -> None:
    from .winapi import hotkeys

    mods, vk = hotkeys.parse_hotkey("Ctrl+Space")
    assert mods == hotkeys.MOD_CONTROL and vk == 0x20
    mods, vk = hotkeys.parse_hotkey("Ctrl+Alt+Space")
    assert mods == (hotkeys.MOD_CONTROL | hotkeys.MOD_ALT) and vk == 0x20
    mods, vk = hotkeys.parse_hotkey("Ctrl+Shift+Space")
    assert mods == (hotkeys.MOD_CONTROL | hotkeys.MOD_SHIFT) and vk == 0x20
    for choice in hotkeys.HOTKEY_CHOICES:
        hotkeys.parse_hotkey(choice)


def test_json_parsing() -> None:
    from .api import response as api_response

    # fenced
    p = api_response.parse_reply('```json\n{"thought":"t","action":{"type":"click","x":100,"y":200}}\n```')
    assert p["action"]["type"] == "click" and p["action"]["x"] == 100
    # prose around it
    p = api_response.parse_reply('Sure! Here is my plan: {"thought":"open it","action":{"type":"open","target":"notepad"}} hope that helps')
    assert p["action"]["target"] == "notepad"
    # finish with summary
    p = api_response.parse_reply('{"action":{"type":"finish","summary":"All done."}}')
    assert p["done"] is True and p["summary"] == "All done."
    # top-level action
    p = api_response.parse_reply('{"thought":"x","type":"double_click","x":10,"y":20}')
    assert p["action"]["type"] == "double_click"
    # aliases
    p = api_response.parse_reply('{"action":{"type":"press","keys":["ctrl","s"]}}')
    assert p["action"]["type"] == "key" and p["action"]["keys"] == "ctrl+s"
    p = api_response.parse_reply('{"action":{"type":"typing","value":"hello"}}')
    assert p["action"]["type"] == "type" and p["action"]["text"] == "hello"
    p = api_response.parse_reply('{"action":{"type":"finish"},"say":"The screen shows Notepad."}')
    assert p["done"] and p["summary"] == "The screen shows Notepad."
    # list wrapping
    p = api_response.parse_reply('[{"thought":"a","action":{"type":"wait","ms":500}}]')
    assert p["action"]["type"] == "wait"
    # invalid
    for bad in ("", "no json here", "```json\n{broken\n```", "[1,2]"):
        try:
            api_response.parse_reply(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} should raise ValueError")


def test_actions_and_safety() -> None:
    from .core import actions, safety

    data = {"safety": {"ask_risky": True, "confirm_all": False, "dry_run": False}}
    bounds = (0, 0, 1920, 1080)
    assert safety.assess({"type": "click", "x": 10, "y": 20}, "Click", "412, 330", "", data) is None
    assert safety.assess({"type": "type", "text": "hello"},
                         "Type", "“hello”", "", data) is None
    r = safety.assess({"type": "open", "target": "calc.exe"}, "Open", "calc.exe", "", data)
    assert r is not None
    r = safety.assess({"type": "click", "x": 1, "y": 2}, "Click", "Delete file", "I will delete it", data)
    assert r is not None and "delete" in r
    r = safety.assess({"type": "type", "text": "my password is hunter2"}, "Type", "…", "", data)
    assert r is not None
    strict = {"safety": {"ask_risky": True, "confirm_all": True, "dry_run": False}}
    assert safety.assess({"type": "click", "x": 1, "y": 2}, "Click", "", "", strict) is not None
    assert safety.assess({"type": "wait", "ms": 10}, "Wait", "", "", strict) is None
    off = {"safety": {"ask_risky": False, "confirm_all": False, "dry_run": False}}
    assert safety.assess({"type": "open", "target": "x.exe"}, "Open", "", "", off) is None

    # describe
    title, detail = actions.describe_action({"type": "click", "x": 500, "y": 500}, bounds)
    assert title == "Click" and detail == "960, 540", (title, detail)
    title, detail = actions.describe_action({"type": "scroll", "amount": -3}, bounds)
    assert title == "Scroll down"
    title, _ = actions.describe_action({"type": "key", "keys": "ctrl+s"}, bounds)
    assert title == "Press"

    # dry-run execute must not touch the machine
    ok, msg = actions.execute_action({"type": "click", "x": 500, "y": 500}, bounds, None, True)
    assert ok and "Dry run" in msg
    ok, msg = actions.execute_action({"type": "open", "target": "notepad"}, bounds, None, True)
    assert ok and "Dry run" in msg
    ok, msg = actions.execute_action({"type": "close_app", "target": "notepad"}, bounds, None, True)
    assert ok and "Dry run" in msg, msg
    ok, msg = actions.execute_action({"type": "close_app", "target": "  "}, bounds, None, True)
    assert not ok and "Close needs" in msg, msg
    ok, msg = actions.execute_action({"type": "type", "text": ""}, bounds, None, True)
    assert not ok and "Nothing to type" in msg
    ok, msg = actions.execute_action({"type": "press_unknown_key"}, bounds, None, True)
    assert not ok
    assert safety.assess({"type": "close_app", "target": "notepad"}, "Close", "notepad", "", data) is not None


def test_resolver() -> None:
    from .winapi import apps

    assert apps.resolve("notepad") == "notepad.exe"
    assert apps.resolve("Calculator") == "calc.exe"
    assert apps.resolve("settings") == "ms-settings:"
    assert apps.resolve("https://example.com") == "https://example.com"
    assert apps.resolve("example.com") == "https://example.com"
    downloads = apps.resolve("downloads")
    assert Path(downloads).name == "Downloads"
    assert apps.resolve("ms-settings:display") == "ms-settings:display"
    c_root = apps.resolve("c drive")
    assert c_root.upper() == "C:\\" and Path(c_root).exists()
    assert apps.resolve("drive C") == c_root
    assert apps.resolve("c:") == c_root
    assert apps.resolve("this pc") == "explorer.exe"
    for bad in ("zzqqx notarealapp 123", "This PC in file exp", "open nothing here"):
        try:
            apps.resolve(bad)
        except apps.OpenError:
            pass
        else:
            raise AssertionError(f"resolve({bad!r}) should fail")


def test_screenshot() -> None:
    from .winapi import screenshot

    jpeg, bounds, full = screenshot.capture_for_model(1280, True)
    assert jpeg[:2] == b"\xff\xd8", "not a JPEG"
    assert 1000 < len(jpeg) < 2_000_000
    left, top, w, h = bounds
    assert w > 200 and h > 200 and full[0] >= w and full[1] >= h


def test_windows_module() -> None:
    from .winapi import windows

    wins = windows.list_windows(limit=10)
    assert isinstance(wins, list)
    assert isinstance(windows.active_window_title(), str)
    assert windows.close_windows("zzqqxnonexistentapp123") == []


def test_planner_cancel() -> None:
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from .api import client

    release = threading.Event()

    class SlowHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length:
                self.rfile.read(length)
            release.wait(5.0)
            body = json.dumps({
                "choices": [{"message": {"content": '{"action":{"type":"finish","summary":"late"}}'}}]
            }).encode("utf-8")
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *_args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        planner = client.Planner({
            "model": {
                "provider": "custom",
                "model": "slow-test",
                "base_url": f"http://127.0.0.1:{server.server_port}/v1",
                "_api_key": "",
                "_provider_info": {"needs_key": False},
            }
        })
        for _ in range(2):
            cancel = threading.Event()
            timer = threading.Timer(0.15, cancel.set)
            timer.start()
            started = time.monotonic()
            try:
                planner.chat(
                    [{"role": "user", "content": "hi"}],
                    timeout=(2, 5), cancel=cancel,
                )
            except client.PlannerCancelled:
                pass
            else:
                raise AssertionError("slow request should have been cancelled")
            finally:
                timer.cancel()
            elapsed = time.monotonic() - started
            assert elapsed < 1.0, f"cancel took {elapsed:.2f}s"
    finally:
        release.set()
        server.shutdown()
        server.server_close()


def test_voice_and_tts_capabilities() -> None:
    from .config import Config
    from .core import tts, voice

    ok, msg = voice.voice_supported()
    assert ok and isinstance(msg, str), msg
    assert tts.tts_supported(), "pyttsx3 (Windows SAPI) should be available"
    cfg = Config()
    assert cfg.get("voice", "enabled") is True
    assert cfg.get("voice", "engine") == "local"
    assert cfg.get("voice", "local_model") == "base.en"
    assert cfg.get("voice", "speak") is True
    ok2, msg2 = voice.stt_supported(cfg)
    assert ok2 and isinstance(msg2, str), msg2
    bundled = voice.bundled_model_path("base.en")
    assert bundled.is_dir() and (bundled / "model.bin").is_file(), (
        f"bundled offline speech model missing at {bundled}"
    )
    resolved = voice.resolve_local_model("base.en")
    assert Path(resolved).resolve() == bundled.resolve(), resolved
    assert voice.local_model_available("base.en")


def test_version() -> None:
    assert __version__


TESTS = [
    ("version", test_version),
    ("dpapi secrets", test_dpapi),
    ("config roundtrip + no plaintext key", test_config_roundtrip),
    ("provider registry + NVIDIA", test_provider_registry),
    ("app data + log path resolution", test_paths_resolution),
    ("instant commands", test_instant_commands),
    ("typing suggestions", test_command_suggestions),
    ("system index search + open", test_system_index_search_and_open),
    ("key map invalid input", test_keymap_invalid),
    ("hotkey parsing", test_hotkey_parse),
    ("model JSON parsing", test_json_parsing),
    ("model request cancellation", test_planner_cancel),
    ("actions + safety gate", test_actions_and_safety),
    ("app resolver", test_resolver),
    ("screen capture + grid", test_screenshot),
    ("window enumeration", test_windows_module),
    ("voice/tts capability detection", test_voice_and_tts_capabilities),
]


def run_self_test() -> int:
    passed = 0
    failed = 0
    for name, fn in TESTS:
        ok, err = _check(name, fn)
        if ok:
            passed += 1
            print(f"  PASS  {name}")
        else:
            failed += 1
            print(f"  FAIL  {name}: {err}")
    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1
