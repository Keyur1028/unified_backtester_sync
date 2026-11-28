import json
import os
from threading import BoundedSemaphore, Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from google.genai.types import GenerateContentResponse

import assistant
from assistant_jobs import AssistantJobs, AssistantQueueFull
from gemini_provider import ANALYSIS_MODEL, MODEL


def generated(fields):
    return GenerateContentResponse.model_validate({
        "candidates": [{
            "content": {"parts": [{"text": json.dumps(fields)}], "role": "model"},
            "finishReason": "STOP",
        }],
    })


def draft_output(expression):
    return {"name": "Short-term reversal", "expression": expression,
            "rationale": "Rank recent losses above recent gains.", "limitations": []}


class AssistantWorkflowTest(unittest.TestCase):
    def test_full_length_prompt_is_planned_audited_and_repaired(self):
        first = "Generate a five-day return mean-reversion signal.\n"
        last = "\nUse larger scores for recent losers. Avoid fundamental inputs."
        middle = ("Detailed research context.\n" * 2000)[:assistant.MAX_PROMPT_CHARS - len(first) - len(last)]
        hypothesis = first + middle + last
        sections = assistant.split_hypothesis(hypothesis)
        self.assertEqual(len(hypothesis), assistant.MAX_PROMPT_CHARS)
        self.assertEqual("".join(sections), hypothesis)
        self.assertTrue(all(len(section) <= assistant.SECTION_CHARS for section in sections))

        calls = []
        audited = 0

        def provider(**kwargs):
            nonlocal audited
            model = kwargs["model"].removeprefix("models/")
            message = json.loads(kwargs["contents"][-1].parts[0].text)
            fields = kwargs["config"].response_json_schema["properties"]
            if "signal" in fields:
                self.assertEqual(model, MODEL)
                self.assertEqual(message["section"], sections[message["number"] - 1])
                calls.append("plan")
                return generated({"signal": "Five-day reversal", "rules": ["Buy recent losers"], "other_requests": []})
            self.assertEqual(model, ANALYSIS_MODEL)
            self.assertEqual(message["hypothesis"], hypothesis)
            self.assertEqual(len(message["requirements"]), len(sections))
            if "issues" in fields:
                calls.append("audit")
                audited += 1
                return generated({"issues": ["Use a five-day return instead of 20-day momentum."] if audited == 1 else [],
                                  "limitations": ["Portfolio controls are configured in Run settings."]})
            if "previous_draft" in message:
                calls.append("repair")
                self.assertIn("five-day", message["issues"][0])
                return generated(draft_output("-rank(close / ts_delay(close, 5) - 1)"))
            calls.append("draft")
            return generated(draft_output("rank(momentum_20)"))

        progress = []
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "offline-test-placeholder"}),
            patch("google.genai.models.Models.generate_content", side_effect=provider),
        ):
            result = assistant.draft(hypothesis, progress=progress.append)
        self.assertEqual(calls, ["plan"] * len(sections) + ["draft", "audit", "repair", "audit"])
        self.assertEqual(result["expression"], "-rank(close / ts_delay(close, 5) - 1)")
        self.assertEqual(result["fields_used"], ["close"])
        self.assertEqual(len(result["limitations"]), 1)
        self.assertIn("Repairing the draft", progress)

    def test_invalid_short_output_receives_engine_error_and_is_repaired(self):
        def provider(**kwargs):
            message = json.loads(kwargs["contents"][-1].parts[0].text)
            if "previous_draft" not in message:
                return generated(draft_output("group_rank(momentum_20)"))
            self.assertIn("memberships", message["issues"][0])
            return generated(draft_output("-rank(momentum_5)"))

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "offline-test-placeholder"}),
            patch("google.genai.models.Models.generate_content", side_effect=provider) as request,
        ):
            result = assistant.draft("Rank five-day losing stocks above winning stocks.")
        self.assertEqual(result["expression"], "-rank(momentum_5)")
        self.assertEqual(request.call_count, 2)

    def test_prompt_limits_are_explicit(self):
        self.assertEqual(len(assistant.validate_hypothesis("😀" * 48_000)), 48_000)
        with self.assertRaisesRegex(ValueError, "48,000"):
            assistant.validate_hypothesis("x" * 48_001)


class AssistantQueueTest(unittest.TestCase):
    def test_queue_bound_and_running_cancellation(self):
        queue = AssistantJobs(BoundedSemaphore(2))
        started, release = Event(), Event()

        def task(argument, *, progress):
            progress("Reading requirements 1/2")
            started.set()
            release.wait(2)
            progress("Drafting the expression")
            return {"expression": argument}

        first = queue.submit(task, "rank(close)")["id"]
        try:
            self.assertTrue(started.wait(1))
            self.assertEqual(queue.get(first)["stage"], "Reading requirements 1/2")
            others = [queue.submit(task, "rank(close)")["id"] for _ in range(3)]
            with self.assertRaises(AssistantQueueFull):
                queue.submit(task, "rank(close)")
            for job in others:
                self.assertEqual(queue.cancel(job)["status"], "cancelled")
            self.assertEqual(queue.cancel(first)["status"], "cancelling")
        finally:
            release.set()
        deadline = monotonic() + 2
        while monotonic() < deadline and queue.get(first)["status"] == "cancelling":
            sleep(0.01)
        cancelled = queue.get(first)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertIsNone(cancelled["result"])


if __name__ == "__main__":
    unittest.main()
