"""Registered provider selection, OpenRouter requests and per-member providers."""

import copy
import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from llm_verifier import pipeline
from llm_verifier.config import normalize_provider
from llm_verifier.errors import InfrastructureError, VerifierError
from llm_verifier.files import read_json
from llm_verifier.jsonutil import canonical, digest, loads
from llm_verifier.judges import member_provider
from llm_verifier.provider import HttpResponse, HttpTransport, Provider, _http_worker, provider_endpoint
from tests.support import REPO, completion, example, reseal
from tests.test_committees import PROFILE, committee, sequence

ROUTER = {"name": "openrouter", "model": "vendor/test-model"}
ONLY_ROUTER_KEY = {"OPENROUTER_API_KEY": "router-only", "OPENAI_API_KEY": ""}


def routed(raw):
    raw["provider"] = dict(ROUTER)


class Selection(unittest.TestCase):
    def test_openai_remains_the_omitted_default_with_identical_hashes(self):
        omitted = normalize_provider({"model": "test-model"})
        self.assertEqual(normalize_provider({"name": "openai", "model": "test-model"}), omitted)
        self.assertNotIn("name", omitted)
        self.assertEqual(provider_endpoint(omitted), "https://api.openai.com/v1/chat/completions")

    def test_openrouter_defaults_to_zero_retention_without_collection(self):
        config = normalize_provider(ROUTER)
        self.assertEqual((config["name"], config["zdr"], config["data_collection"]), ("openrouter", True, "deny"))
        self.assertNotIn("upstream", config)
        self.assertEqual(provider_endpoint(config), "https://openrouter.ai/api/v1/chat/completions")
        explicit = normalize_provider({**ROUTER, "zdr": False, "data_collection": "allow", "upstream": "vendor-cloud/eu"})
        self.assertEqual((explicit["zdr"], explicit["data_collection"], explicit["upstream"]), (False, "allow", "vendor-cloud/eu"))

    def test_unknown_names_and_cross_provider_settings_are_rejected(self):
        for raw, code in [
            ({"name": "anthropic", "model": "x"}, "provider_unsupported"),
            ({"name": None, "model": "x"}, "provider_unsupported"),
            ({"name": ["openrouter"], "model": "x"}, "provider_unsupported"),
            ({"model": "test-model", "zdr": True}, "provider_settings"),
            ({"model": "test-model", "upstream": "vendor"}, "provider_settings"),
            ({**ROUTER, "background": True}, "provider_settings"),
            ({**ROUTER, "reasoning_effort": "max"}, "provider_settings"),
            ({**ROUTER, "zdr": "yes"}, "provider_settings"),
            ({**ROUTER, "data_collection": "deny-all"}, "provider_settings"),
            ({**ROUTER, "upstream": ["vendor"]}, "provider_settings"),
            ({**ROUTER, "upstream": "Vendor Cloud"}, "provider_settings"),
            ({**ROUTER, "model": "unqualified"}, "explicit_provider_model_required"),
            ({**ROUTER, "model": "openrouter/auto"}, "explicit_provider_model_required"),
            ({**ROUTER, "model": "a/b/c"}, "explicit_provider_model_required"),
            ({"model": "vendor/test-model"}, "explicit_provider_model_required"),
        ]:
            with self.subTest(raw=raw), self.assertRaisesRegex(VerifierError, "^" + code + "$"):
                normalize_provider(raw)

    def test_every_schema_documents_the_same_member_provider_settings(self):
        from llm_verifier.judges import MEMBER_SETTINGS
        definitions = [read_json(REPO / "docs" / name)["$defs"]["judgeProvider"]
                       for name in ("config.schema.json", "judging.schema.json", "judge-catalog.schema.json")]
        self.assertTrue(all(d == definitions[0] for d in definitions))
        self.assertEqual(set(definitions[0]["properties"]), MEMBER_SETTINGS)

    def test_members_switching_provider_name_their_model_and_drop_foreign_settings(self):
        base = normalize_provider({"model": "test-model", "background": True, "reasoning_effort": "high"})
        with self.assertRaisesRegex(VerifierError, "judge_member_provider_model_required"):
            member_provider(base, {"name": "openrouter"})
        member = normalize_provider(member_provider(base, ROUTER))
        self.assertEqual(member, normalize_provider({**ROUTER, "reasoning_effort": "high"}))
        back = normalize_provider(member_provider(normalize_provider({**ROUTER, "upstream": "vendor"}),
                                                  {"name": "openai", "model": "test-model"}))
        self.assertEqual(back, normalize_provider({"model": "test-model"}))
        same = normalize_provider(member_provider(normalize_provider(ROUTER), {"zdr": False}))
        self.assertEqual((same["name"], same["model"], same["zdr"]), ("openrouter", ROUTER["model"], False))


class Requests(unittest.TestCase):
    def test_request_routing_policy_and_qualified_provenance(self):
        config = normalize_provider({**ROUTER, "upstream": "vendor", "reasoning_effort": "high"})
        transport = Mock()
        transport.request.return_value = completion({"kind": "judgment"}, model="vendor/test-model-2026", id="gen-1")
        provider = Provider(config, transport=transport, api_key="dummy")
        messages = [{"role": "system", "content": "rules"}]
        decision, provenance = provider.review(messages, {"type": "object"}, 100, 4)
        self.assertEqual(decision, {"kind": "judgment"})
        self.assertEqual(loads(transport.request.call_args.args[0]), {
            "model": "vendor/test-model", "messages": messages, "max_completion_tokens": 8192, "stream": False,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "llm_verifier_decision_v1", "strict": True, "schema": {"type": "object"}}},
            "provider": {"allow_fallbacks": False, "require_parameters": True, "data_collection": "deny",
                         "zdr": True, "only": ["vendor"]},
            "reasoning": {"effort": "high", "exclude": True}})
        self.assertEqual((provenance["provider"], provenance["endpoint"], provenance["returned_model"]),
                         ("openrouter", "https://openrouter.ai/api/v1/chat/completions", "vendor/test-model-2026"))
        self.assertEqual(provenance["provider_config_sha256"], digest(config))

    def test_openrouter_retries_http_200_embedded_transient_errors(self):
        config = normalize_provider({**ROUTER, "max_attempts": 3})
        ok = completion({"kind": "judgment"}, model="vendor/test-model", id="gen-2")
        cases = [
            (b"   \n  " + canonical({"error": {"code": 504, "message": "PRIVATE upstream timeout"}}), "provider_server_error"),
            (canonical({"error": {"code": 502, "message": "PRIVATE bad gateway"}}), "provider_server_error"),
            (canonical({"error": {"code": 429, "message": "PRIVATE rate limited"}}), "provider_rate_limited"),
            (canonical({"error": {"code": 408, "message": "PRIVATE request timeout"}}), "provider_timeout"),
            (canonical({"id": "gen-1", "object": "chat.completion", "model": "vendor/test-model",
                        "choices": [{"index": 0, "finish_reason": "error",
                                     "error": {"code": 503, "message": "PRIVATE choice failure"}}]}), "provider_server_error"),
        ]
        for body, expected_error in cases:
            with self.subTest(expected_error=expected_error, body=body[:48]):
                transport = Mock()
                transport.request.side_effect = [HttpResponse(200, body), ok]
                events = []
                sleeps = []
                provider = Provider(config, transport=transport, api_key="dummy", sleeper=sleeps.append)
                decision, provenance = provider.review([{"role": "system", "content": "rules"}],
                                                       {"type": "object"}, 100, 4, observer=events.append)
                self.assertEqual(decision, {"kind": "judgment"})
                self.assertEqual(provenance["attempts"], 2)
                self.assertEqual(len(sleeps), 1)
                self.assertEqual(events[0]["http_status"], 200)
                self.assertEqual(events[0]["error"], expected_error)
                self.assertNotIn("PRIVATE", json.dumps(events))

    def test_openrouter_http_200_transient_errors_exhaust_attempts_and_skip_non_transient(self):
        config = normalize_provider({**ROUTER, "max_attempts": 2})
        for code, expected in ((504, "provider_server_error"), (429, "provider_rate_limited"), (408, "provider_timeout")):
            with self.subTest(exhausted=code):
                transport = Mock()
                transport.request.side_effect = [HttpResponse(200, canonical({"error": {"code": code, "message": "PRIVATE"}}))] * 2
                provider = Provider(config, transport=transport, api_key="dummy", sleeper=lambda _: None)
                with self.assertRaisesRegex(InfrastructureError, "^" + expected + "$"):
                    provider.review([{"role": "system", "content": "rules"}], {"type": "object"}, 100, 4)
                self.assertEqual(transport.request.call_count, 2)
        for code in (400, 401, 402, 403, True, "502"):
            with self.subTest(non_transient=code):
                transport = Mock()
                transport.request.return_value = HttpResponse(200, canonical({"error": {"code": code, "message": "PRIVATE"}}))
                provider = Provider(config, transport=transport, api_key="dummy", sleeper=lambda _: None)
                with self.assertRaisesRegex(InfrastructureError, "^provider_response_invalid_envelope$"):
                    provider.review([{"role": "system", "content": "rules"}], {"type": "object"}, 100, 4)
                self.assertEqual(transport.request.call_count, 1)
        # OpenAI behavior is unchanged: HTTP 200 error envelopes fail immediately without retry.
        openai_transport = Mock()
        openai_transport.request.return_value = HttpResponse(200, canonical({"error": {"code": 504, "message": "PRIVATE"}}))
        openai_provider = Provider(normalize_provider({"model": "test-model", "max_attempts": 3}),
                                   transport=openai_transport, api_key="dummy", sleeper=lambda _: None)
        with self.assertRaisesRegex(InfrastructureError, "^provider_response_invalid_envelope$"):
            openai_provider.review([{"role": "system", "content": "rules"}], {"type": "object"}, 100, 4)
        self.assertEqual(openai_transport.request.call_count, 1)

    def test_failure_capture_keeps_qualified_models_but_not_qualified_ids(self):
        from llm_verifier.diagnostics import response_capture
        captured = response_capture(canonical({"id": "gen/1", "model": "vendor/test-model", "usage": {}}))
        self.assertEqual(captured.get("model"), "vendor/test-model")
        self.assertNotIn("id", captured)

    def test_each_provider_reads_only_its_registered_key(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "openai-only", "OPENROUTER_API_KEY": ""}):
            with self.assertRaisesRegex(InfrastructureError, "provider_credential_missing"):
                Provider(normalize_provider(ROUTER))
            self.assertEqual(Provider(normalize_provider({"model": "test-model"}))._key, "openai-only")
        with patch.dict("os.environ", ONLY_ROUTER_KEY):
            self.assertEqual(Provider(normalize_provider(ROUTER))._key, "router-only")
            with self.assertRaisesRegex(InfrastructureError, "provider_credential_missing"):
                Provider(normalize_provider({"model": "test-model"}))

    def test_transport_connects_only_to_the_registered_host_and_path(self):
        for name, host, path in (("openai", "api.openai.com", "/v1/chat/completions"),
                                 ("openrouter", "openrouter.ai", "/api/v1/chat/completions")):
            with self.subTest(name=name), patch("llm_verifier.provider.http.client.HTTPSConnection") as connection:
                connection.return_value.getresponse.return_value = Mock(status=401)
                result = HttpTransport(name)._request_in_child(b"{}", "dummy", 5, 1024)
                self.assertEqual(result.status, 401)
                self.assertEqual(connection.call_args.args, (host,))
                self.assertEqual(connection.return_value.request.call_args.args[:2], ("POST", path))
        with self.assertRaisesRegex(InfrastructureError, "provider_unsupported"):
            HttpTransport("example.com")

    def test_worker_uses_the_named_provider_and_never_background_for_openrouter(self):
        seen = []
        def child(self, body, *args, **kwargs):
            seen.append(self.name); return HttpResponse(200, b"{}")
        metadata = canonical({"key": "dummy", "timeout": 1, "limit": 1024, "name": "openrouter"}) + b"\n"
        output = io.BytesIO()
        with patch("sys.stdin", SimpleNamespace(buffer=io.BytesIO(metadata + b'{"background":true}'))), \
             patch("sys.stdout", SimpleNamespace(buffer=output)), \
             patch.object(HttpTransport, "_request_in_child", child), \
             patch("llm_verifier.provider.request_background") as background:
            _http_worker()
        background.assert_not_called()
        self.assertEqual(seen, ["openrouter"])
        self.assertEqual(output.getvalue(), b"200\n{}")


class Pipeline(unittest.TestCase):
    def test_openrouter_review_is_official_and_publishable(self):
        with example(mutate=routed) as (root, effective, intake):
            self.assertEqual(effective["config"]["provider"]["name"], "openrouter")
            initial = pipeline.execute(intake)
            decision = read_json(root / "simulation.json")["initial_decision"]
            hosts = []
            def request(self, body, *args):
                hosts.append(self.name); return completion(decision, model="vendor/test-model")
            with patch.dict("os.environ", ONLY_ROUTER_KEY), patch.object(HttpTransport, "request", autospec=True, side_effect=request):
                first = pipeline.review(intake, initial)
            self.assertFalse(first["simulation"])
            self.assertEqual(first["data"]["provenance"]["provider"], "openrouter")
            self.assertEqual(hosts, ["openrouter"])
            result = pipeline.finalize(intake, initial, first, root / "score.json", root / "dossier.json",
                                       results_path=root / "accepted.json")
            self.assertTrue(read_json(root / "score.json")["valid"])
            self.assertEqual(pipeline.export_results(result), read_json(root / "accepted.json"))

    def test_forged_provider_provenance_is_rejected(self):
        with example(mutate=routed) as (root, _, intake):
            initial = pipeline.execute(intake)
            decision = read_json(root / "simulation.json")["initial_decision"]
            with patch.dict("os.environ", ONLY_ROUTER_KEY), patch.object(HttpTransport, "request", return_value=completion(decision)):
                first = pipeline.review(intake, initial)
            for field, value in (("provider", "openai"), ("endpoint", "https://api.openai.com/v1/chat/completions")):
                with self.subTest(field=field):
                    forged = copy.deepcopy(first)
                    forged["data"]["provenance"][field] = value
                    with self.assertRaisesRegex(VerifierError, "untrusted_provider_provenance"):
                        pipeline.dossier(intake, initial, reseal(forged))

    def test_committee_members_can_mix_providers(self):
        spec = {**PROFILE, "overrides": {"defender": {"provider": dict(ROUTER)}}}
        limits = {"total_provider_requests": 6, "total_review_tokens": 6 * 8192}
        with committee(judging=spec, limits=limits) as (root, effective, intake):
            members = {m["id"]: m["provider"] for m in effective["judging"]["committee"]["members"]}
            self.assertEqual(members["defender"], normalize_provider(ROUTER))
            self.assertNotIn("name", members["proof"])
            initial = pipeline.execute(intake)
            replies = iter(sequence(read_json(root / "simulation.json")["initial_decision"], "dismissed"))
            calls = []
            def request(self, body, *args):
                calls.append((self.name, json.loads(body)["model"])); return completion(next(replies))
            keys = {"OPENAI_API_KEY": "openai-key", "OPENROUTER_API_KEY": "router-key"}
            with patch.dict("os.environ", keys), patch.object(HttpTransport, "request", autospec=True, side_effect=request):
                first = pipeline.review(intake, initial)
            self.assertFalse(first["simulation"])
            by_member = {r["member_id"]: r["provenance"]["provider"] for r in first["data"]["reviews"]}
            self.assertEqual(by_member["defender"], "openrouter")
            self.assertEqual({v for k, v in by_member.items() if k != "defender"}, {"openai"})
            self.assertIn(("openrouter", "vendor/test-model"), calls)
            pipeline.finalize(intake, initial, first, root / "score.json", root / "dossier.json")
            self.assertTrue(read_json(root / "score.json")["valid"])


if __name__ == "__main__":
    unittest.main()
