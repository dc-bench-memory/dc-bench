"""The harness's run handling: resuming, refusing mixed results, errors, interrupts."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import dcbench
from dcbench import cli, report, runner
from dcbench.data import load_cases
from dcbench.llm import LLM, LLMError
from conftest import DATA


class Server:
    """An OpenAI-compatible mock. `mode`: answer (first option), 400, 500, or tokenize."""

    def __init__(self, mode="answer", tokens=1000, context=None):
        self.mode, self.tokens, self.context, self.requests = mode, tokens, context, []
        srv = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if srv.context is None:
                    return self._send(404, {"error": "no"})
                self._send(200, {"data": [{"id": "m", "max_model_len": srv.context}]})

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                srv.requests.append((self.path, req))
                if self.path.endswith("/tokenize"):
                    return self._send(200, {"count": srv.tokens})
                if srv.mode in ("400", "500"):
                    return self._send(int(srv.mode), {"error": f"mock {srv.mode}"})
                if "structured_outputs" in req:
                    opts = req["structured_outputs"]["json"]["properties"]["answer"]["enum"]
                    content = json.dumps({"reasoning": "r", "answer": opts[0]})
                else:
                    content = "notes"
                self._send(200, {"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                                 "usage": {"prompt_tokens": 7}})

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


def write_method(folder, body, name="mine.py"):
    path = os.path.join(folder, name)
    with open(path, "w") as fh:
        fh.write(body)
    return path


METHOD = '''import dcbench
class Last(dcbench.Memory):
    def reset(self, task, rules): self.a = []
    def update(self, step): self.a.append(step.action)
    def render(self): return "\\n".join(self.a[-{k}:])
'''


def run(server, method, out, *extra):
    cli.main(["eval", "--method", method + ":Last", "--domains", "railplan", "--limit", "4",
              "--agent-url", server.url, "--agent-model", "m", "--data", DATA, "--out", out,
              "--workers", "4", *extra])
    with open(os.path.join(out, "summary.json")) as fh:
        return json.load(fh)


def test_resume_refuses_changed_method_and_model(server, tmp_path):
    out = str(tmp_path / "run")
    m = write_method(str(tmp_path), METHOD.replace("{k}", "5"))
    run(server, m, out)
    n = len(server.requests)
    run(server, m, out)                                   # same run: nothing to do
    assert len(server.requests) == n
    write_method(str(tmp_path), METHOD.replace("{k}", "9"))
    with pytest.raises(SystemExit, match="method_source"):
        run(server, m, out)
    with pytest.raises(SystemExit, match="agent_model"):
        cli.main(["eval", "--method", m + ":Last", "--domains", "railplan", "--limit", "4",
                  "--agent-url", server.url, "--agent-model", "other", "--data", DATA, "--out", out])
    s = run(server, m, out, "--overwrite")                # discards and rebuilds
    assert s["L2"]["pairs"]["all"] == 4 and len(server.requests) == n + 16


def test_changed_prompt_is_rescored(server, tmp_path):
    cases = load_cases(DATA, ["railplan"], limit=2)
    path = str(tmp_path / "l2.jsonl")
    llm = LLM(server.url, "m")
    items, _ = runner.items_from_memories(cases, {c.pair_id: ("x", "y") for c in cases}, "memory")
    runner.score_items(items, llm, path, 2, "L2")
    assert len(server.requests) == 4
    runner.score_items(items, llm, path, 2, "L2")
    assert len(server.requests) == 4
    items, _ = runner.items_from_memories(cases, {c.pair_id: ("x", "z") for c in cases}, "memory")
    runner.score_items(items, llm, path, 2, "L2")         # only the B histories changed
    assert len(server.requests) == 6


@pytest.mark.parametrize("mode,final", [("400", True), ("500", False)])
def test_rejected_requests_are_final(tmp_path, mode, final):
    s = Server(mode)
    try:
        llm = LLM(s.url, "m", retries=0)
        cases = load_cases(DATA, ["railplan"], limit=1)
        items, _ = runner.items_from_memories(cases, {c.pair_id: ("x", "y") for c in cases}, "memory")
        path = str(tmp_path / "l2.jsonl")
        runner.score_items(items, llm, path, 2, "L2")
        rows = runner.read_rows(path)
        assert len(rows) == 2 and all(r["retry"] is (not final) for r in rows)
        assert all(f"HTTP {mode}" in r["error"] for r in rows)
        runner.score_items(items, llm, path, 2, "L2")     # rerun: retries only the retryable
        assert len(runner.read_rows(path)) == (2 if final else 4)
    finally:
        s.close()


def test_report_counts_only_the_current_cases():
    cases = load_cases(DATA, ["railplan"], limit=10)
    rows = {}
    for c in cases:
        for arm in "AB":
            rows[c.pair_id + arm] = {"pair_id": c.pair_id, "arm": arm, "correct": True, "predicted": "x"}
    s = report.level_summary(cases[:3], rows)
    assert s["pairs"]["all"] == 3 and s["missing_pairs"] == 0 and s["history_accuracy"] == 100.0


def test_method_file_can_import_its_neighbour(tmp_path, server):
    write_method(str(tmp_path), "K = 3\n", "helper_mod.py")
    m = write_method(str(tmp_path), "from helper_mod import K\n" + METHOD.replace("{k}", "K"))
    cls = runner.load_method(m + ":Last")
    assert cls.__module__ == "_dcbench_method_mine"
    with pytest.raises(SystemExit, match="no class"):
        runner.load_method(m + ":Nope")


def test_share_prefix_off_gives_the_same_memory():
    class Notes(dcbench.Memory):
        def reset(self, task, rules): self.n = []
        def update(self, step): self.n.append(step.action)
        def render(self): return "|".join(self.n)

    class NoShare(Notes):
        share_prefix = False

    for c in load_cases(DATA, ["deskflow"], limit=5):
        assert runner.build_case(c, Notes, None) == runner.build_case(c, NoShare, None)


def test_query_is_written_without_either_history():
    seen = []

    class Store(dcbench.ExternalMemory):
        def reset(self, task, rules): self.items = []
        def insert(self, step): self.items.append(step.action)
        def retrieve(self, query): return [query]
        def make_query(self, task, observation, default):
            seen.append(len(self.items))
            return default

    c = load_cases(DATA, ["railplan"], limit=1)[0]
    out = runner.build_case(c, Store, None)
    assert seen == [0] and out["A"] == out["B"] == c.query


def test_max_model_len_sizes_the_output_like_the_paper():
    s = Server(tokens=60000)
    try:
        llm = LLM(s.url, "m", max_model_len=65536)
        llm.answer("p", ["a", "b"], 1500, True)
        sent = [r for p, r in s.requests if p.endswith("/chat/completions")][-1]
        assert sent["max_tokens"] == 65536 - 60000 - 256
        assert any(p == "/tokenize" for p, _ in s.requests)
        s.tokens = 63000                                   # leaves < 3072 for the answer
        with pytest.raises(LLMError) as e:
            llm.answer("p", ["a", "b"], 1500, True)
        assert e.value.final
    finally:
        s.close()


def test_a_smaller_server_context_is_respected(capsys):
    s = Server(tokens=28000, context=32768)
    try:
        llm = LLM(s.url, "m", max_model_len=65536)
        llm.answer("p", ["a", "b"], 1500, True)
        sent = [r for p, r in s.requests if p.endswith("/chat/completions")][-1]
        assert sent["max_tokens"] == 32768 - 28000 - 256
        assert "max-model-len 32768" in capsys.readouterr().out
        s.tokens = 30000                                   # leaves < 3072 of the server's context
        with pytest.raises(LLMError) as e:
            llm.answer("p", ["a", "b"], 1500, True)
        assert e.value.final
    finally:
        s.close()
