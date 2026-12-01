"""Функциональное тестирование (практическая работа №6): сценарии TC-xx из курсовой.
Windows и сеть подменены. Проверяются нормальные, неверные и граничные данные.
Сценарии, требующие настоящих Word, Spotify, Wi-Fi и микрофона, здесь не проверяются (они ручные)."""
import ast
import datetime
import os
import string
import time

import pytest

import i18n
import kazakh
import notes as N
import pcctl
import reminders as R

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _lang():
    i18n.set_lang("ru")


# TC-01 · FR-03 · казахская фраза → канонная команда
@pytest.mark.parametrize("phrase,canon", [
    ("ютубты аш", "открой ютуб"), ("қараңғы тема қос", "включи темную тему"),
    ("дыбысты арттыр", "громче"), ("флешканы шығар", "извлеки флешку"),
])
def test_tc01_kazakh_valid(phrase, canon):
    assert kazakh.canon(phrase) == canon


@pytest.mark.parametrize("phrase", ["", "   ", "бла бла бла", "аш"])
def test_tc01_kazakh_invalid_returns_none(phrase):
    assert kazakh.canon(phrase) is None


def test_tc01_kazakh_very_long_input_does_not_crash():
    start = time.perf_counter()
    kazakh.canon("ютубты аш " * 2000)
    assert time.perf_counter() - start < 2.0


# TC-02 · FR-04 · открыть сайт: известный и неизвестный
def test_tc02_open_known_site(actions, monkeypatch):
    opened = []
    monkeypatch.setattr(actions, "web", lambda url: opened.append(url))
    actions.handle("открой ютуб")
    assert opened == ["https://www.youtube.com"]


def test_tc02_open_unknown_does_not_crash(actions, monkeypatch):
    monkeypatch.setattr(actions, "web", lambda url: None)
    assert actions.handle("открой абракадабра") is not None


# TC-03 · FR-05 · поиск: с запросом и без
def test_tc03_search_with_query(actions, monkeypatch):
    opened = []
    monkeypatch.setattr(actions, "web", lambda url: opened.append(url))
    actions.handle("найди в гугле рецепт борща")
    assert opened and "google" in opened[0] and "%D0%B1%D0%BE%D1%80%D1%89" in opened[0]


def test_tc03_search_without_query_asks(actions, monkeypatch):
    opened = []
    monkeypatch.setattr(actions, "web", lambda url: opened.append(url))
    r = actions.handle("найди в гугле")
    assert not opened and r is not None


# TC-04 · FR-06 · громкость: граничные значения
@pytest.mark.parametrize("phrase,start,expected", [
    ("громкость 50", 20, 50), ("громкость 100", 20, 100), ("громкость 0", 20, 0),
    ("громкость 150", 20, 100), ("громче", 95, 100), ("тише на 200", 30, 0),
])
def test_tc04_volume_is_clamped(actions, monkeypatch, phrase, start, expected):
    import actions as A
    seen = []
    monkeypatch.setattr(A, "get_volume", lambda: start)
    monkeypatch.setattr(A, "set_volume", lambda n: seen.append(n))
    actions.handle(phrase)
    assert seen == [expected]


# TC-06 · FR-08 · напоминания: разбор времени, хранение, повреждённый файл
NOW = datetime.datetime(2026, 11, 14, 10, 30)


def test_tc06_parse_valid_and_invalid():
    when, rest = R.parse_when("через 10 минут позвонить маме", NOW)
    assert when == NOW + datetime.timedelta(minutes=10) and rest == "позвонить маме"
    assert R.parse_when("позвонить маме", NOW)[0] is None


def test_tc06_reminder_survives_restart_and_fires(tmp_path):
    path = str(tmp_path / "reminders.json")
    a = R.Reminders(path, clock=lambda: NOW)
    a.add(NOW + datetime.timedelta(minutes=5), "позвонить маме")
    b = R.Reminders(path, clock=lambda: NOW)            # «перезапуск»
    assert len(b.upcoming()) == 1
    assert b.due(NOW) == []
    assert len(b.due(NOW + datetime.timedelta(minutes=6))) == 1


def test_tc06_corrupted_file_does_not_crash(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text("{не json", encoding="utf-8")
    assert R.Reminders(str(path), clock=lambda: NOW).upcoming() == []


# TC-07 · FR-09 · системные функции: граничные значения
@pytest.mark.parametrize("n,expected", [(0, "0 Б"), (1023, "1023 Б"), (1024, "1 КБ"),
                                        (1024 ** 2, "1 МБ"), (1024 ** 3, "1 ГБ")])
def test_tc07_human_size_boundaries(n, expected):
    assert pcctl.human_size(n) == expected


@pytest.mark.parametrize("n,expected", [(1024 ** 2 - 1, "1 МБ"), (1024 ** 3 - 1, "1 ГБ")])
def test_tc07_human_size_just_below_unit(n, expected):
    """Чуть меньше единицы не должно давать «1024 КБ»: округляется в следующую единицу."""
    assert pcctl.human_size(n) == expected


def test_tc07_offscreen_boundary():
    screen = (0, 0, 1920, 1080)
    assert not pcctl.is_offscreen((1860, 100, 2400, 600), screen)   # видно ровно 60 px
    assert pcctl.is_offscreen((1861, 100, 2400, 600), screen)       # видно 59 px


def test_tc07_invalid_settings_page_and_missing_disk():
    assert pcctl.settings_page("") is None and pcctl.settings_page("абракадабра") is None


def test_tc07_missing_disk_returns_none():
    class FakePsutil:
        @staticmethod
        def disk_usage(path):
            raise FileNotFoundError(path)
    assert pcctl.disk_info(FakePsutil, "Q") is None


# TC-08 · FR-10 · подтверждение опасного действия
def test_tc08_confirmation_runs_only_in_time(actions):
    import actions as A
    ran = []
    actions.pending = lambda: ran.append(1) or A.Reply("готово")
    actions.pending_until = time.time() + 20
    actions.handle("да")
    assert ran == [1]


def test_tc08_expired_confirmation_does_nothing(actions):
    import actions as A
    ran = []
    actions.pending = lambda: ran.append(1) or A.Reply("готово")
    actions.pending_until = time.time() - 1
    actions.handle("да")
    assert ran == []


def test_tc08_no_cancels(actions):
    ran = []
    actions.pending = lambda: ran.append(1)
    actions.pending_until = time.time() + 20
    actions.handle("нет")
    assert ran == [] and actions.pending is None


# TC-09 · FR-11 · заметки о пользователе
def test_tc09_notes_add_duplicate_empty_clear(tmp_path):
    n = N.Notes(str(tmp_path / "notes.md"))
    n.add("я учусь в 10 классе")
    n.add("я учусь в 10 классе")
    n.add("   ")
    assert n.items() == ["я учусь в 10 классе"]
    n.clear()
    assert n.items() == []


# TC-10 · FR-12/FR-13 · каждый line("ключ", …) в коде передаёт все поля шаблона на обоих языках
def _line_calls():
    for name in sorted(os.listdir(ROOT)):
        if not name.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(ROOT, name), encoding="utf-8").read())
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "line"
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                if any(k.arg is None for k in node.keywords):
                    continue                                  # **kwargs: заранее не проверить
                yield name, node.lineno, node.args[0].value, {k.arg for k in node.keywords}


def test_tc10_every_line_call_supplies_all_template_fields():
    problems = []
    for name, lineno, key, given in _line_calls():
        for lang in ("ru", "kk"):
            template = i18n.TEXT[lang].get(key)
            if not isinstance(template, str):
                continue
            need = {f for _, f, _, _ in string.Formatter().parse(template) if f}
            if not need <= given:
                problems.append(f"{name}:{lineno} {key} [{lang}] не хватает {sorted(need - given)}")
    assert not problems, "\n".join(problems)


# TC-11 · FR-02 · пустой и очень длинный ввод
@pytest.mark.parametrize("text", ["", "   ", ".", "?!"])
def test_tc11_empty_input_does_not_crash(actions, text):
    actions.handle(text)


def test_tc12_very_long_input_is_fast_and_safe(actions, monkeypatch):
    monkeypatch.setattr(actions, "web", lambda url: None)
    start = time.perf_counter()
    actions.handle("а" * 5000)
    assert time.perf_counter() - start < 3.0

