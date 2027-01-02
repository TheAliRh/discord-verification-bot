# Known warnings

Baseline: Python 3.12.3, 210 tests passing, 10 warnings in the pytest summary,
plus one startup warning and one config notice outside that count.

| Done | Warning | Source | Action | Priority |
| --- | --- | --- | --- | --- |
| [ ] | `NotAppKeyWarning` (6 occurrences) | `web/server.py`, `app["bot"] = bot` | Use a `web.AppKey[discord.Client]` for both the write and the read. | Low, easy |
| [ ] | `TextInput.label` is deprecated (3) | `tests/test_captcha_module.py` reads `modal.answer.label` | Move modals to `discord.ui.Label` and update tests. Needs `discord.py>=2.6` in `pyproject.toml`. | Medium |
| [ ] | `BasicAuth` and the `auth` parameter are deprecated | `core/sms_sender.py` (aiohttp 3.14) | Send the header built by `aiohttp.encode_basic_auth()` and raise the `aiohttp` lower bound to a version that has it. Needed before aiohttp 4. | Medium, easy |
| [ ] | `audioop` is deprecated (1) | Inside `discord.py` | None here. On Python 3.13+ `discord.py` installs `audioop-lts`. | None |
| [ ] | `asyncio_default_fixture_loop_scope` is unset | `pytest-asyncio`, at startup | Set it to `function` in `pytest.ini`. | Medium, easy |
| [ ] | `ignoring pytest config in pyproject.toml` | Pytest is configured in two files; `pytest.ini` wins | Keep one of the two. | Medium, easy |

## Not verified

- Python 3.13, although `pyproject.toml` lists it as supported.
- Dependencies have only lower bounds, so a newer Ruff, Mypy or pytest can change these results.
