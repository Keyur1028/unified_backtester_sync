import json
import os
import unittest
from unittest.mock import call, patch

from google.genai.errors import ClientError, ServerError
from google.genai.types import GenerateContentResponse

import assistant
from gemini_provider import describe_failure


def response(**fields):
    return GenerateContentResponse.model_validate({
        "candidates": [{"content": {"parts": [{"text": json.dumps(fields)}], "role": "model"},
                        "finishReason": "STOP"}],
    })


def server_error():
    return ServerError(503, {"error": {"status": "UNAVAILABLE", "message": "Provider details"}})


class GeminiFailuresTest(unittest.TestCase):
    def test_real_adapter_recovers_after_transient_server_error(self):
        result = response(name="Momentum", expression="rank(momentum_20)", rationale="Rank recent returns.")
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "offline-test-placeholder"}),
            patch("google.genai.models.Models.generate_content", side_effect=[server_error(), result]) as request,
            patch.object(assistant, "sleep") as delay,
        ):
            draft = assistant.draft("Rank by momentum")
            self.assertEqual(draft["fields_used"], ["momentum_20"])
            self.assertEqual(request.call_count, 2)
            self.assertEqual(request.call_args.kwargs["model"].removeprefix("models/"), "gemini-3.1-flash-lite")
            self.assertEqual(request.call_args.kwargs["config"].response_mime_type, "application/json")
            delay.assert_called_once_with(0.5)

    def test_persistent_server_error_stops_after_three_attempts(self):
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "offline-test-placeholder"}),
            patch("google.genai.models.Models.generate_content", side_effect=server_error()) as request,
            patch.object(assistant, "sleep") as delay,
        ):
            with self.assertRaises(ServerError) as caught:
                assistant.draft("Rank by momentum")
            failure = describe_failure(caught.exception)
            self.assertEqual((failure.kind, failure.http_status, failure.upstream_status),
                             ("AssistantUnavailable", 503, 503))
            self.assertNotIn("Provider details", failure.message)
            self.assertEqual(request.call_count, 3)
            self.assertEqual(delay.call_args_list, [call(0.5), call(1)])

    def test_rate_limit_wrapped_by_langchain_has_no_retry(self):
        error = ClientError(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "Project details"}})
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "offline-test-placeholder"}),
            patch("google.genai.models.Models.generate_content", side_effect=error) as request,
            patch.object(assistant, "sleep") as delay,
        ):
            with self.assertRaises(Exception) as caught:
                assistant.draft("Rank by momentum")
            failure = describe_failure(caught.exception)
            self.assertEqual((failure.kind, failure.http_status, failure.upstream_status), ("AssistantQuota", 429, 429))
            self.assertNotIn("Project details", failure.message)
            request.assert_called_once()
            delay.assert_not_called()

    def test_invalid_key_is_classified_without_exposing_the_payload(self):
        error = ClientError(400, {"error": {"status": "INVALID_ARGUMENT", "message": "Credential details",
                                          "details": [{"reason": "API_KEY_INVALID"}]}})
        failure = describe_failure(error)
        self.assertEqual((failure.kind, failure.upstream_status), ("AssistantKey", 400))
        self.assertNotIn("Credential details", failure.message)


if __name__ == "__main__":
    unittest.main()
