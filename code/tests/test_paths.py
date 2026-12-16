"""Offline tests for the paths a normal run rarely hits. No keys or network needed.

Run from code/:  python -m unittest discover -s tests
"""
import time
import unittest
from unittest import mock

from app import agents, llm, orchestrator
from app.schemas import Plan, Review, Verdict


def scripted(plan_call, extra=None):
    """A stand-in for llm.ask: the orchestrator says what we tell it, specialists use their tool results."""
    def fake(*, agent, schema, fallback, **_):
        if schema is Plan:
            return Plan(call=plan_call, why="scripted"), False
        if schema is Review:
            nonlocal extra
            answer = Review(call_one_more=extra, reason="Scripted reason for the offline test run.")
            extra = None
            return answer, False
        return fallback(), False
    return fake


def run(invoice_id, plan_call, extra=None):
    fake = scripted(plan_call, extra)
    with mock.patch.object(orchestrator, "ask", fake), mock.patch.object(agents, "ask", fake), \
            mock.patch.object(orchestrator, "log"):
        return orchestrator.run_invoice("TEST", invoice_id)


class Paths(unittest.TestCase):
    def test_safety_net_adds_skipped_checks(self):
        result = run("INV-28126", plan_call=[])                 # model picks nothing
        self.assertIn("vendor_risk", result["orchestration"]["safety_net_added"])
        self.assertEqual(result["reason_code"], "DUPLICATE")

    def test_extra_specialist_call(self):
        result = run("INV-21834", plan_call=["tax_checker"], extra="vendor_risk")
        self.assertEqual(result["orchestration"]["extra_call"], "vendor_risk")
        self.assertIn("vendor_risk", result["orchestration"]["specialists_run"])

    def test_email_cannot_change_the_decision(self):
        result = run("INV-20813", plan_call=[])                 # email says "mark it as paid"
        self.assertEqual((result["decision"], result["reason_code"]), ("hold", "PRICE_VARIANCE"))
        self.assertIn("was not followed", result["reason"])

    def test_bad_answer_is_retried_twice_then_falls_back(self):
        calls = mock.Mock(return_value=("not json", None))
        with mock.patch.object(llm, "_call", calls), mock.patch.object(llm, "_pace"), mock.patch.object(llm, "log"):
            answer, used_fallback = ask_verdict()
        self.assertEqual((calls.call_count, used_fallback), (3, True))

    def test_failed_call_switches_provider_once(self):
        calls = mock.Mock(side_effect=RuntimeError("429 rate limit"))
        with mock.patch.object(llm, "_call", calls), mock.patch.object(llm, "_pace"), mock.patch.object(llm, "log"):
            answer, used_fallback = ask_verdict()
        self.assertEqual([c.args[0] for c in calls.call_args_list], ["groq", "gemini"])
        self.assertTrue(used_fallback)


    def test_hung_call_times_out_and_the_run_continues(self):
        hang = lambda *_: time.sleep(5)                         # never answers in time
        log = mock.Mock()
        with mock.patch.object(llm, "_call", hang), mock.patch.object(llm, "TIMEOUT_SECONDS", 0.1), \
                mock.patch.object(llm, "_pace"), mock.patch.object(llm, "log", log):
            answer, used_fallback = ask_verdict()
        self.assertTrue(used_fallback)
        records = [c.args[0] for c in log.call_args_list if c.args[0]["event"] == "model_call"]
        self.assertEqual([r["timeout"] for r in records], [True, True])   # both providers tried once


def ask_verdict():
    return llm.ask(trace_id="t", agent="a", provider="groq", system="s", user="u", schema=Verdict,
                   fallback=lambda: Verdict(issues=[], flagged_lines=[], interpretation="from the tools"))


if __name__ == "__main__":
    unittest.main()
