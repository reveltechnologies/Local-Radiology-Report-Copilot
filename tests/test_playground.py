"""Tests for the local web playground. No real models and no network beyond 127.0.0.1."""

import http.client
import json
import re
import threading

import pytest

from autocomplete.model import ModelUnavailable
from core.types import ReportContext
from linter import Linter
from linter.rules import laterality, measurements, negation, sex_anatomy
from linter.semantic import RULE_ID as SEMANTIC_ID
from linter.semantic import SemanticChecker
from playground.samples import SAMPLES
from playground.server import STATIC_DIR, make_server
from playground.service import Playground

CTX = {"patient_sex": "F", "modality": "BT", "body_part": "abdomen"}
SECRET = "Gizlikelime"


class FakeCompletion:
    def complete(self, prompt, *, max_tokens, stop, should_stop=None, **kwargs):
        return " boyuttadır."


class FakeJudge:
    def complete_constrained(self, prompt, **kwargs):
        if prompt.rsplit("Sonuç cümlesi:", 1)[-1].startswith("\nKolelitiazis"):
            return (
                '{"contradiction": true, "findings_quote": "Safra kesesinde taş saptanmadı", '
                '"conclusion_quote": "Kolelitiazis mevcuttur"}'
            )
        return '{"contradiction": false}'


class BrokenJudge:
    def complete_constrained(self, prompt, **kwargs):
        raise RuntimeError(prompt)


def missing():
    raise ModelUnavailable("not installed")


class Client:
    def __init__(self, port: int):
        self.port = port

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def post(self, path, data, **headers):
        body = json.dumps(data).encode()
        status, _, raw = self.request("POST", path, body, {"Content-Type": "application/json", **headers})
        return status, json.loads(raw)


@pytest.fixture
def serve():
    running = []

    def start(**kwargs) -> Client:
        options = {"load_completion": FakeCompletion, "load_semantic": lambda: SemanticChecker(FakeJudge())}
        service = Playground(**{**options, **kwargs})
        server = make_server(service, port=0)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        running.append((server, service))
        return Client(server.server_address[1])

    yield start
    for server, service in running:
        server.shutdown()
        server.server_close()
        service.close()


# --- page -------------------------------------------------------------------------

def test_serves_the_page_with_a_strict_policy(serve) -> None:
    status, headers, body = serve().request("GET", "/")
    assert status == 200 and b"<textarea" in body
    policy = headers["Content-Security-Policy"]
    assert "default-src 'none'" in policy and "http" not in policy and "unsafe" not in policy
    assert headers["Cache-Control"] == "no-store"


def test_page_uses_no_outside_resources_and_no_storage() -> None:
    for path in STATIC_DIR.iterdir():
        text = path.read_text(encoding="utf-8").replace("http://www.w3.org/2000/svg", "")
        assert not re.search(r"https?://|@import|localStorage|sessionStorage|indexedDB|console\.", text), path.name
    # Browser spell checkers can send text to the cloud.
    assert 'spellcheck="false"' in (STATIC_DIR / "index.html").read_text(encoding="utf-8")


def test_only_listens_on_this_computer(serve) -> None:
    server = make_server(Playground(), port=0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


@pytest.mark.parametrize("path", ["/../server.py", "/server.py", "/static/../service.py", "/api/none"])
def test_unknown_paths(serve, path: str) -> None:
    assert serve().request("GET", path)[0] == 404


def test_other_websites_cannot_use_the_server(serve) -> None:
    client = serve()
    data = {"text": "a", "context": CTX}
    assert client.post("/api/lint", data, Host="evil.example")[0] == 403
    assert client.post("/api/lint", data, Origin="http://evil.example")[0] == 403
    assert client.request("POST", "/api/lint", json.dumps(data), {"Content-Type": "text/plain"})[0] == 415
    assert client.post("/api/lint", data, Origin=f"http://127.0.0.1:{client.port}")[0] == 200


@pytest.mark.parametrize(
    "data",
    [[], {}, {"text": 1, "context": CTX}, {"text": "a", "context": {"patient_sex": "X"}}, {"text": "a", "context": 3}],
)
def test_bad_input_is_rejected(serve, data) -> None:
    assert serve().post("/api/lint", data)[0] == 400


# --- autocomplete -----------------------------------------------------------------

def suggest(client: Client, text: str, cursor: int | None = None):
    cursor = len(text) if cursor is None else cursor
    status, data = client.post("/api/suggest", {"text": text, "cursor": cursor, "context": CTX})
    assert status == 200
    return data["suggestion"]


def test_template_and_history_suggestions_one_word_by_default(serve) -> None:
    client = serve()
    status, _, raw = client.request("GET", "/api/setup")
    assert status == 200 and json.loads(raw)["mode"] == "word"
    assert suggest(client, "Bulgular:\nKaraciğer boyutu ") == {"text": "normal", "source": "template"}
    assert suggest(client, "Bulgular:\nSağ akciğer üst ") == {"text": "lobda", "source": "history"}
    assert suggest(client, "Bulgular:\nkolelit") == {"text": "iazis", "source": "template"}


def test_sentence_mode_can_be_chosen(serve) -> None:
    client = serve()
    assert client.post("/api/mode", {"mode": "sentence"}) == (200, {"mode": "sentence"})
    assert suggest(client, "Bulgular:\nKaraciğer boyutu ") == {
        "text": "normal olup parankim dansitesi homojendir.",
        "source": "template",
    }
    assert suggest(client, "Bulgular:\nSağ akciğer üst ") == {
        "text": "lobda ___ mm nodül izlendi.",
        "source": "history",
    }
    assert client.post("/api/mode", {"mode": "paragraph"})[0] == 400
    assert client.post("/api/mode", {"mode": "word"}) == (200, {"mode": "word"})
    assert suggest(client, "Bulgular:\nKaraciğer boyutu ")["text"] == "normal"


def test_cursor_is_counted_in_utf16_units(serve) -> None:
    text = "🙂\nBulgular:\nKaraciğer boyutu "
    assert suggest(serve(), text, len(text) + 1)["source"] == "template"


def test_cursor_out_of_range(serve) -> None:
    assert serve().post("/api/suggest", {"text": "a", "cursor": 9, "context": CTX})[0] == 400


def test_model_suggestions_only_when_turned_on(serve) -> None:
    client = serve()
    text = "Bulgular:\nPankreas normal "
    assert suggest(client, text) is None
    assert client.post("/api/model", {"enabled": True}) == (200, {"enabled": True})
    assert suggest(client, text) == {"text": "boyuttadır.", "source": "model"}
    client.post("/api/model", {"enabled": False})
    assert suggest(client, text) is None


def test_missing_models_give_a_turkish_message(serve) -> None:
    client = serve(load_completion=missing, load_semantic=missing)
    for path, data in (("/api/model", {"enabled": True}), ("/api/semantic", {"text": "a", "context": CTX})):
        status, answer = client.post(path, data)
        assert status == 503 and "kurulu değil" in answer["error"]


def test_rules_only_never_loads_a_model(serve) -> None:
    def forbidden():
        raise AssertionError("a model was loaded")

    client = serve(load_completion=forbidden, load_semantic=forbidden, rules_only=True)
    status, _, raw = client.request("GET", "/api/setup")
    setup = json.loads(raw)
    assert setup["rules_only"] and not setup["model"]["installed"] and not setup["semantic"]["installed"]
    for path, data in (("/api/model", {"enabled": True}), ("/api/semantic", {"text": "a", "context": CTX})):
        assert client.post(path, data)[0] == 503
    report = "Bulgular: Sağ böbrekte taş.\nSonuç: Sol böbrekte taş."
    status, answer = client.post("/api/lint", {"text": report, "context": CTX})
    assert status == 200 and [i["rule_id"] for i in answer["issues"]] == ["laterality"]


# --- linter -----------------------------------------------------------------------

def test_lint_offsets_are_utf16(serve) -> None:
    text = "🙂\nBulgular:\nProstat doğaldır.\n"
    _, data = serve().post("/api/lint", {"text": text, "context": CTX})
    (issue,) = data["issues"]
    units = text.encode("utf-16-le")
    assert units[issue["start"] * 2 : issue["end"] * 2].decode("utf-16-le") == "Prostat"
    assert issue["rule_id"] == "sex_anatomy" and "Cinsiyet" in issue["message"]


def test_semantic_check(serve) -> None:
    text = SAMPLES[1].text
    status, data = serve().post("/api/semantic", {"text": text, "context": CTX})
    assert status == 200 and data["failed"] == 0 and data["checked"] == 2
    (issue,) = data["issues"]
    assert text[issue["start"] : issue["end"]] == "Kolelitiazis mevcuttur"


def test_semantic_check_says_when_there_was_nothing_to_check(serve) -> None:
    _, data = serve().post("/api/semantic", {"text": "Karaciğer doğal.", "context": CTX})
    assert data == {"issues": [], "checked": 0, "failed": 0, "cancelled": False}


def test_layer2_is_loaded_and_warmed_up_in_the_background() -> None:
    judge = SemanticChecker(FakeJudge())
    service = Playground(load_semantic=lambda: judge)
    try:
        service.preload_semantic().join(timeout=10)
        assert judge.stats.warm_up_seconds is not None and judge.stats.calls == 0
        result = service.semantic(SAMPLES[1].text, ReportContext(**CTX))
        assert result["issues"] and judge.stats.calls > 0
    finally:
        service.close()


def test_a_failed_preload_is_reported_by_the_first_check(serve) -> None:
    service = Playground(load_semantic=missing)
    try:
        service.preload_semantic().join(timeout=10)  # no exception in the background
        with pytest.raises(ModelUnavailable):
            service.semantic(SAMPLES[1].text, ReportContext(**CTX))
    finally:
        service.close()


def test_no_preload_after_closing() -> None:
    def forbidden():
        raise AssertionError("loaded after closing")

    service = Playground(load_semantic=forbidden)
    service.close()
    service.preload_semantic().join(timeout=10)


def test_semantic_failures_are_not_reported_as_all_clear(serve) -> None:
    client = serve(load_semantic=lambda: SemanticChecker(BrokenJudge()))
    _, data = client.post("/api/semantic", {"text": SAMPLES[1].text, "context": CTX})
    assert data == {"issues": [], "checked": 2, "failed": 2, "cancelled": False}


# --- English switch ---------------------------------------------------------------

def test_every_rule_and_sample_has_an_english_text() -> None:
    script = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    rules = re.search(r"const RULES_EN = \{(.*?)\n\};", script, re.S).group(1)
    assert set(re.findall(r"^  (\w+):", rules, re.M)) == {
        laterality.RULE_ID, negation.RULE_ID, sex_anatomy.RULE_ID, measurements.UNIT_ID, measurements.RANGE_ID, SEMANTIC_ID,
    }
    names = re.search(r"const SAMPLES_EN = \{(.*?)\n\};", script, re.S).group(1)
    assert set(re.findall(r"^  (\w+):", names, re.M)) == {s.id for s in SAMPLES}


def test_both_languages_have_the_same_texts() -> None:
    script = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    turkish, english = (
        re.findall(r"^    (\w+):", re.search(rf"^  {lang}: \{{\n(.*?)^  \}},", script, re.S | re.M).group(1), re.M)
        for lang in ("tr", "en")
    )
    assert turkish == english and len(turkish) > 20


# --- privacy ----------------------------------------------------------------------

def test_report_text_is_never_printed(serve, capfd) -> None:
    class Leaky(Linter):
        def lint(self, report, context):
            raise RuntimeError(report)

    client = serve(linter=Leaky(), load_semantic=lambda: SemanticChecker(BrokenJudge()))
    text = f"Bulgular:\n{SECRET} izlendi.\nSonuç:\n{SECRET}.\n"
    status, answer = client.post("/api/lint", {"text": text, "context": CTX})
    assert status == 500 and SECRET not in json.dumps(answer)
    client.post("/api/semantic", {"text": text, "context": CTX})
    client.request("GET", f"/{SECRET}")
    out, err = capfd.readouterr()
    assert SECRET not in out + err


# --- samples ----------------------------------------------------------------------

# --- usage counts ------------------------------------------------------------------

def test_usage_counts_are_saved_as_numbers_only(serve, tmp_path) -> None:
    usage = tmp_path / "usage.json"
    client = serve(usage_file=usage)
    assert json.loads(client.request("GET", "/api/setup")[2])["usage"] is True

    shown = suggest(client, "Bulgular:\nKaraciğer boyutu ")
    assert client.post("/api/usage/accepted", {"source": shown["source"]}) == (200, {})
    assert client.post("/api/usage/accepted", {"source": "Sağ böbrek"})[0] == 400

    text = f"Bulgular:\nSağ böbrekte {SECRET} taş izlendi.\nSonuç:\nSol böbrekte taş.\n"
    client.post("/api/lint", {"text": text, "context": CTX})
    client.post("/api/lint", {"text": text + " ", "context": CTX})
    assert client.post("/api/usage/finish", {"text": text, "context": CTX}) == (200, {})

    saved = usage.read_text(encoding="utf-8")
    assert SECRET not in saved and "taş" not in saved and "Sol" not in saved
    data = json.loads(saved)
    assert data["reports"] == 1
    assert data["suggestions"]["word"][shown["source"]] == {"shown": 1, "accepted": 1}
    assert data["issues"]["laterality"] == {"shown": 1, "fixed": 0, "dismissed": 0, "left": 1}


def test_an_empty_report_is_not_counted(serve, tmp_path) -> None:
    usage = tmp_path / "usage.json"
    client = serve(usage_file=usage)
    client.post("/api/lint", {"text": "  ", "context": CTX})
    client.post("/api/usage/finish", {"text": "  ", "context": CTX})
    assert json.loads(usage.read_text(encoding="utf-8"))["reports"] == 0


def test_counts_carry_over_and_a_damaged_file_is_kept_aside(tmp_path) -> None:
    usage = tmp_path / "usage.json"
    first = Playground(usage_file=usage)
    first.accepted("template")
    first.close()
    second = Playground(usage_file=usage)
    assert second.usage().to_dict()["suggestions"]["word"]["template"]["accepted"] == 1
    second.close()

    usage.write_text("not json", encoding="utf-8")
    third = Playground(usage_file=usage)
    assert third.usage().to_dict()["reports"] == 0
    assert (tmp_path / "usage.bad").read_text(encoding="utf-8") == "not json"
    third.close()


def test_samples_show_what_they_promise(serve) -> None:
    found = {}
    for sample in SAMPLES:
        issues = Linter().lint(sample.text, ReportContext(**sample.context))
        found[sample.id] = {i.rule_id for i in issues}
    assert found == {
        "rules": {"laterality", "sex_anatomy", "measurement_unit", "negation"},
        "reworded": set(),  # only Layer 2 can see it
        "clean": set(),
    }
    status, _, raw = serve().request("GET", "/api/setup")
    assert status == 200 and [s["id"] for s in json.loads(raw)["samples"]] == list(found)
