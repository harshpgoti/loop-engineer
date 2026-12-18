"""token_profile.py: requests counted once, stages split, subagents included, results ranked."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import token_profile as tp  # noqa: E402


def assistant(request: str, read: int, *, write: int = 10, output: int = 5, at: str = "", calls=()) -> dict:
    return {
        "type": "assistant", "requestId": request, "timestamp": at,
        "message": {"id": f"m-{request}", "model": "test-model",
                    "usage": {"input_tokens": 1, "cache_read_input_tokens": read,
                              "cache_creation_input_tokens": write, "output_tokens": output},
                    "content": [{"type": "tool_use", "id": f"{request}-{i}", "name": "Bash", "input": {"command": c}}
                                for i, c in enumerate(calls)]},
    }


def result(tool_id: str, content) -> dict:
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id, "content": content}]}}


class TokenProfile(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def write(self, name: str, entries: list[dict], tail: str = "") -> Path:
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(e) for e in entries) + "\n" + tail, encoding="utf-8")
        return path

    def chain(self) -> Path:
        return self.write("s1.jsonl", [
            assistant("r1", 100, at="01", calls=["loop session-start --text x"]),
            assistant("r2", 200, at="02", calls=["edit"]),
            assistant("r3", 300, at="03", calls=["loop verify stage implement"]),
            assistant("r4", 400, at="04", calls=["python app/scripts/loop_cli.py verify stage review"]),
            assistant("r5", 500, at="06"),
        ])

    def test_a_request_split_over_lines_counts_once_with_its_final_usage(self):
        path = self.write("s.jsonl", [assistant("r1", 100, output=1), assistant("r1", 100, output=9),
                                      assistant("r2", 250)])
        main = tp.profile(path)["main"]
        self.assertEqual((2, 350, 250, 14), (main["requests"], main["cache_read_input_tokens"],
                                             main["peak_cache_read_input_tokens"], main["output_tokens"]))
        self.assertEqual(261, main["peak_context_tokens"])
        self.assertEqual((111, 150), (main["first_context_tokens"], main["context_growth_tokens"]))

    def test_a_request_repeated_in_a_second_file_counts_once(self):
        one = self.write("a.jsonl", [assistant("r1", 100)])
        two = self.write("b.jsonl", [assistant("r1", 100), assistant("r2", 200)])
        seen: set[str] = set()
        self.assertEqual([1, 1], [tp.profile(p, seen)["main"]["requests"] for p in (one, two)])

    def test_stages_end_at_their_verify_call(self):
        stages = tp.profile(self.chain())["stages"]
        self.assertEqual({"start": 1, "implement": 2, "review": 1, "closeout": 1},
                         {name: s["main"]["requests"] for name, s in stages.items()})

    def test_one_request_that_closes_two_stages_names_both(self):
        path = self.write("s.jsonl", [assistant("r1", 1, calls=["loop verify stage diagnose; loop verify stage test"])])
        self.assertEqual(["diagnose+test"], list(tp.profile(path)["stages"]))

    def test_without_stage_calls_everything_is_the_session(self):
        path = self.write("s.jsonl", [assistant("r1", 1), assistant("r2", 2)])
        self.assertEqual(["session"], list(tp.profile(path)["stages"]))

    def test_subagents_count_in_their_stage_and_not_in_the_main_thread(self):
        path = self.chain()
        for name, meta, at in (("agent-a", {"agentType": "loop-engineer:review"}, "02"),
                               ("agent-b", {"agentType": "Explore", "description": "Find it"}, "035")):
            self.write(f"s1/subagents/{name}.jsonl", [assistant(name, 50, at=at)])
            (self.tmp / f"s1/subagents/{name}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        data = tp.profile(path)
        self.assertEqual((5, 2, 7), tuple(data[k]["requests"] for k in ("main", "subagents", "all")))
        self.assertEqual({"agent-a": "review", "agent-b": "implement"},
                         dict(zip(("agent-a", "agent-b"), (r["stage"] for r in data["subagent_runs"]))))

    def test_largest_results_are_ranked_named_and_capped(self):
        entries = [assistant("r", 1, calls=[f"cmd{i}" for i in range(12)])]
        entries += [result(f"r-{i}", "x" * i) for i in range(11)]
        entries.append(result("r-11", [{"type": "text", "text": "y" * 99}, {"type": "image"}]))
        top = tp.profile(self.write("s.jsonl", entries))["largest_tool_results"]
        self.assertEqual(10, len(top))
        self.assertEqual({"tool": "Bash: cmd11", "chars": 99, "thread": "main"}, top[0])

    def test_torn_lines_are_skipped(self):
        path = self.write("s.jsonl", [assistant("r1", 1)], tail='{"type": "assis')
        self.assertEqual(1, tp.profile(path)["main"]["requests"])

    def test_cli_saves_a_profile_that_compare_reads(self):
        out = self.tmp / "out" / "p.json"
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(0, tp.main([str(self.chain()), "--out", str(out)]))
            self.assertEqual(0, tp.main(["--compare", str(out), str(out)]))
        self.assertIn("| review (main) | 1 |", text.getvalue())
        self.assertIn("| main thread: requests | 5 | 5 | +0% |", text.getvalue())

    def test_a_missing_transcript_is_an_error(self):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(2, tp.main([str(self.tmp / "none.jsonl")]))
            self.assertEqual(2, tp.main([]))


if __name__ == "__main__":
    unittest.main()
