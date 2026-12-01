"""Облачный «мозг»: определение сервиса по ключу, выбор модели, запросы к настоящему (локальному) HTTP-серверу."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import cloud_ai
import i18n
from cloud_ai import Cloud, CloudError


# ------------------------------------------------------------------ ключ → сервис
@pytest.mark.parametrize("key,kind", [
    ("AIzaSyA-example", "google"), ("AQ.Ab8RN6", "google"), ("sk-or-v1-abc", "openrouter"),
    ("sk-ant-api03-xyz", "anthropic"), ("nvapi-abcdef", "nvidia"), ("sk-" + "a1" * 16, "deepseek"),
    ("sk-proj-abc123", "openai"), ("", None), ("hello", None),
])
def test_key_prefix_detection(key, kind):
    assert cloud_ai.kind_of(key) == kind


def test_describe_key():
    assert cloud_ai.describe_key("nvapi-x") == "NVIDIA"
    assert cloud_ai.describe_key("junk") is None
    assert cloud_ai.describe_key("", "http://localhost:1234") == "OpenAI-compatible"


@pytest.mark.parametrize("given,expected", [
    ("localhost:1234", "http://localhost:1234/v1"),
    ("http://localhost:1234/v1/", "http://localhost:1234/v1"),
    ("https://example.com/v1/chat/completions", "https://example.com/v1"),
    ("", ""),
])
def test_normalize_base(given, expected):
    assert cloud_ai.normalize_base(given) == expected


# ------------------------------------------------------------------ выбор модели
def test_pick_google_prefers_newest_plain_flash():
    ids = ["models/gemini-2.0-flash", "models/gemini-2.5-flash", "models/gemini-2.5-flash-lite",
           "models/gemini-2.5-pro", "models/text-embedding-004", "models/gemini-2.5-flash-preview-tts"]
    assert cloud_ai.pick_model("google", ids) == "gemini-2.5-flash"


def test_pick_openrouter_takes_free_chat_model():
    ids = ["openai/gpt-4o", "meta-llama/llama-3.3-70b-instruct:free", "qwen/qwen3-8b:free"]
    assert cloud_ai.pick_model("openrouter", ids) == "meta-llama/llama-3.3-70b-instruct:free"


def test_pick_nvidia_skips_embedding_and_reasoning_models():
    """Выбираем быструю разговорную модель: «думающие» (reasoning, gpt-oss) тратят лимит токенов на рассуждения."""
    ids = ["nvidia/nv-embedqa-e5-v5", "nvidia/llama-3.2-nv-rerankqa", "meta/llama-3.1-8b-instruct",
           "openai/gpt-oss-20b", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"]
    assert cloud_ai.pick_model("nvidia", ids) == "meta/llama-3.1-8b-instruct"


def test_pick_nvidia_does_not_choose_the_reasoning_model_from_the_bug_report():
    """Из kar.log: KAR выбрала nemotron-...-reasoning, из-за чего «2+2» давало «Жауап бос шықты»."""
    ids = ["nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", "meta/llama-3.3-70b-instruct"]
    assert cloud_ai.pick_model("nvidia", ids) == "meta/llama-3.3-70b-instruct"


def test_pick_nvidia_uses_a_reasoning_model_only_when_nothing_else_exists():
    assert cloud_ai.pick_model("nvidia", ["openai/gpt-oss-20b"]) == "openai/gpt-oss-20b"


def test_pick_deepseek_and_openai():
    assert cloud_ai.pick_model("deepseek", ["deepseek-reasoner", "deepseek-chat"]) == "deepseek-chat"
    assert cloud_ai.pick_model("openai", ["gpt-4o", "gpt-4o-mini", "gpt-4.1-mini", "whisper-1",
                                          "text-embedding-3-small"]) == "gpt-4.1-mini"


def test_pick_returns_none_when_nothing_suitable():
    assert cloud_ai.pick_model("nvidia", ["nvidia/nv-embedqa-e5-v5"]) is None
    assert cloud_ai.pick_model("google", []) is None


# ------------------------------------------------------------------ разбор ответа «мозга»
@pytest.mark.parametrize("text,expected", [
    ("CMD: открой ютуб", ("cmd", "открой ютуб")),
    ("  cmd:  громче\nпояснение", ("cmd", "громче")),
    ("`CMD: найди борщ`", ("cmd", "найди борщ")),
    ("Астана — столица Казахстана.", ("answer", "Астана — столица Казахстана.")),
    ("CMD:", ("answer", "CMD:")),
])
def test_parse_route(text, expected):
    assert cloud_ai.parse_route(text) == expected


def test_router_prompt_contains_commands_notes_and_language():
    i18n.set_lang("kk")
    prompt = cloud_ai.router_system("- мен 10 сыныптамын")
    assert "CMD:" in prompt and "открой" in prompt and "казахском" in prompt and "10 сыныптамын" in prompt


def test_clean_removes_markdown_emoji_and_thinking():
    assert cloud_ai.clean("<think>hmm</think>**Привет** 😀 мир") == "Привет мир"


# ------------------------------------------------------------------ настоящий HTTP-сервер
class FakeApi(BaseHTTPRequestHandler):
    log = []
    models = ["text-embedding-3", "good-chat-instruct"]
    chat_status = 200
    chat_text = "Привет!"

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        FakeApi.log.append(("GET", self.path, self.headers.get("Authorization")))
        self._send(200, {"data": [{"id": m} for m in FakeApi.models]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeApi.log.append(("POST", self.path, self.headers.get("Authorization"), body))
        if FakeApi.chat_status != 200:
            self._send(FakeApi.chat_status, {"error": {"message": "model not found" if FakeApi.chat_status == 404 else "x"}})
        else:
            self._send(200, {"choices": [{"message": {"content": FakeApi.chat_text}}]})


@pytest.fixture
def server():
    FakeApi.log, FakeApi.models, FakeApi.chat_status, FakeApi.chat_text = [], ["emb-model", "good-chat-instruct"], 200, "Привет!"
    srv = HTTPServer(("127.0.0.1", 0), FakeApi)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_cloud_picks_model_and_sends_authorized_chat(server):
    i18n.set_lang("ru")
    c = Cloud("secret-key", base_url=server)
    assert c.ask("привет") == "Привет!"
    assert c.model == "good-chat-instruct"            # embedding-модель пропущена
    get, post = FakeApi.log[0], FakeApi.log[1]
    assert get[1] == "/v1/models" and get[2] == "Bearer secret-key"
    assert post[1] == "/v1/chat/completions" and post[3]["model"] == "good-chat-instruct"
    assert post[3]["messages"][0]["role"] == "system" and post[3]["messages"][-1]["content"] == "привет"


def test_cloud_remembers_conversation(server):
    c = Cloud("k", base_url=server)
    c.ask("первый вопрос")
    c.ask("второй")
    sent = FakeApi.log[-1][3]["messages"]
    assert [m["content"] for m in sent[1:]] == ["первый вопрос", "Привет!", "второй"]


def test_route_returns_command_or_answer(server):
    c = Cloud("k", base_url=server)
    FakeApi.chat_text = "CMD: открой ютуб"
    assert c.route("ютубты аш") == ("cmd", "открой ютуб")
    FakeApi.chat_text = "Астана."
    assert c.route("столица?") == ("answer", "Астана.")
    assert "CMD:" in FakeApi.log[-1][3]["messages"][0]["content"]     # в запросе — список команд


@pytest.mark.parametrize("status,key", [(401, "ai_auth"), (403, "ai_auth"), (429, "ai_rate"), (500, "ai_status")])
def test_http_errors_become_spoken_messages(server, status, key):
    FakeApi.chat_status = status
    with pytest.raises(CloudError) as e:
        Cloud("k", base_url=server).ask("привет")
    assert e.value.key == key and key in i18n.TEXT["ru"] and key in i18n.TEXT["kk"]


def test_no_connection_is_reported():
    with pytest.raises(CloudError) as e:
        Cloud("k", base_url="http://127.0.0.1:1", timeout=1).ask("привет")
    assert e.value.key == "ai_conn"


def test_removed_model_is_replaced_once(server):
    c = Cloud("k", model="old-removed-model", base_url=server)
    FakeApi.chat_status = 404                          # «model not found» для старой модели
    with pytest.raises(CloudError) as e:
        c.ask("привет")                               # после одной замены тоже 404 → ошибка модели
    assert e.value.key == "ai_model"
    assert sum(1 for r in FakeApi.log if r[0] == "GET") == 1   # список моделей запрошен заново один раз


def test_test_button_does_a_real_roundtrip(server):
    ok, text = Cloud("k", base_url=server).test()
    assert ok and "good-chat-instruct" in text
    FakeApi.chat_status = 401
    ok, text = Cloud("k", base_url=server).test()
    assert not ok and text == i18n.t("ai_auth")


def test_make_brain_from_config():
    assert cloud_ai.make_brain({}) is None
    assert cloud_ai.make_brain({"ai_key": "nvapi-x"}).kind == "nvidia"
    assert cloud_ai.make_brain({"ai_key": "sk-ant-x"}) is None          # Claude обслуживает ai.py
    assert cloud_ai.make_brain({"ai_base_url": "localhost:1234"}).available   # свой сервер без ключа


# ------------------------------------------------------------------ пустые ответы и таймауты
class _Resp:
    def __init__(self, data):
        self.data = json.dumps(data).encode("utf-8")

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _cloud_with(replies):
    """Cloud, у которого вместо сети — заранее заданные ответы (или исключения)."""
    calls = []

    def opener(req, timeout=None):
        calls.append(json.loads(req.data.decode("utf-8")) if req.data else None)
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return _Resp(item)
    c = Cloud("nvapi-x", model="meta/llama-3.1-8b-instruct", opener=opener)
    c.calls = calls
    return c


def _answer(content, **extra):
    return {"choices": [{"message": {"content": content, **extra}, "finish_reason": extra.pop("finish", "stop")}]}


def test_empty_answer_of_a_thinking_model_is_retried_with_a_bigger_token_limit():
    thinking = {"choices": [{"message": {"content": None, "reasoning_content": "думаю…"}, "finish_reason": "length"}]}
    c = _cloud_with([thinking, _answer("4")])
    assert c.ask("2+2") == "4"
    assert [call["max_tokens"] for call in c.calls] == [300, 1200]


def test_really_empty_answer_still_reports_empty():
    c = _cloud_with([{"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]}])
    with pytest.raises(CloudError) as e:
        c.ask("2+2")
    assert e.value.key == "ai_empty"


def test_timeout_is_not_reported_as_no_internet():
    import socket
    import urllib.error
    for error in (TimeoutError("timed out"), urllib.error.URLError(socket.timeout("timed out"))):
        with pytest.raises(CloudError) as e:
            _cloud_with([error]).ask("hello")
        assert e.value.key == "ai_timeout"


def test_real_connection_failure_is_still_reported_as_connection_problem():
    import urllib.error
    with pytest.raises(CloudError) as e:
        _cloud_with([urllib.error.URLError(ConnectionRefusedError("refused"))]).ask("hello")
    assert e.value.key == "ai_conn"


# ------------------------------------------------------------------ модель не сработала → пробуем следующую
def _http_error(code, body=b"{}"):
    import io
    import urllib.error
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(body))


def _auto_cloud(replies, models):
    """Cloud без заданной модели: список моделей и ответы чата подменены."""
    calls = []

    def opener(req, timeout=None):
        if req.data is None:                                     # GET /models
            return _Resp({"data": [{"id": m} for m in models]})
        calls.append(json.loads(req.data.decode("utf-8"))["model"])
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return _Resp(item)
    c = Cloud("nvapi-x", opener=opener)
    c.calls = calls
    return c


def test_server_error_for_an_auto_picked_model_switches_to_the_next_model():
    models = ["meta/llama-3.1-8b-instruct", "mistralai/mistral-7b-instruct-v0.3", "qwen/qwen2-7b-instruct"]
    c = _auto_cloud([_http_error(500), _answer("4")], models)
    assert c.ask("2+2") == "4"
    assert c.calls == ["meta/llama-3.1-8b-instruct", "mistralai/mistral-7b-instruct-v0.3"]


def test_bad_model_is_remembered_for_the_next_questions():
    models = ["meta/llama-3.1-8b-instruct", "mistralai/mistral-7b-instruct-v0.3"]
    c = _auto_cloud([_http_error(500), _answer("a"), _answer("b")], models)
    c.ask("один")
    c.ask("два")
    assert c.calls == ["meta/llama-3.1-8b-instruct", "mistralai/mistral-7b-instruct-v0.3",
                       "mistralai/mistral-7b-instruct-v0.3"]


def test_gives_up_after_three_models_and_reports_server_error():
    models = ["a/llama-3-instruct", "b/mistral-instruct", "c/qwen-instruct", "d/gemma-it"]
    c = _auto_cloud([_http_error(500), _http_error(502), _http_error(503)], models)
    with pytest.raises(CloudError) as e:
        c.ask("hello")
    assert e.value.key == "ai_status" and len(c.calls) == 3


def test_user_chosen_model_is_never_replaced():
    c = _cloud_with([_http_error(500)])
    with pytest.raises(CloudError) as e:
        c.ask("hello")
    assert e.value.key == "ai_status" and len(c.calls) == 1


def test_rate_limit_and_auth_errors_do_not_switch_models():
    models = ["meta/llama-3.1-8b-instruct", "mistralai/mistral-7b-instruct-v0.3"]
    for code, key in ((429, "ai_rate"), (401, "ai_auth")):
        c = _auto_cloud([_http_error(code)], models)
        with pytest.raises(CloudError) as e:
            c.ask("hello")
        assert e.value.key == key and len(c.calls) == 1


# ------------------------------------------------------------------ скорость: средние модели, таймаут → другая модель
def test_nvidia_prefers_a_mid_sized_model_over_huge_and_tiny_ones():
    ids = ["meta/llama-3.1-405b-instruct", "meta/llama-3.1-70b-instruct", "meta/llama-3.1-8b-instruct",
           "meta/llama-3.2-1b-instruct"]
    assert cloud_ai.pick_model("nvidia", ids) == "meta/llama-3.1-8b-instruct"


def test_size_is_read_from_the_name():
    assert cloud_ai._size_b("meta/llama-3.1-8b-instruct") == 8
    assert cloud_ai._size_b("qwen/qwen2.5-coder-32b-instruct") == 32
    assert cloud_ai._size_b("nvidia/nemotron-mini-4b-instruct") == 4
    assert cloud_ai._size_b("mistralai/mixtral-8x7b-instruct-v0.1") == 7
    assert cloud_ai._size_b("google/gemma-it") is None


def test_timeout_of_an_auto_picked_model_switches_to_another_once():
    models = ["meta/llama-3.1-8b-instruct", "mistralai/mistral-7b-instruct-v0.3"]
    c = _auto_cloud([TimeoutError("timed out"), _answer("4")], models)
    assert c.ask("2+2") == "4"
    assert len(c.calls) == 2 and c.calls[0] != c.calls[1]


def test_second_timeout_is_reported_not_retried_forever():
    models = ["meta/llama-3.1-8b-instruct", "mistralai/mistral-7b-instruct-v0.3"]
    c = _auto_cloud([TimeoutError("timed out"), TimeoutError("timed out")], models)
    with pytest.raises(CloudError) as e:
        c.ask("hello")
    assert e.value.key == "ai_timeout" and len(c.calls) == 2
