"""Opt-in score-artifact metrics from accepted structured claims; HTTP is mocked."""
import copy
import unittest

from llm_verifier import pipeline, structured_metrics
from llm_verifier.config import normalize
from llm_verifier.errors import VerifierError
from llm_verifier.files import read_json
from tests.support import example
from tests.test_structured_claims import candidate, judge, verdict

ENVELOPE = {'version': 'dcp-bounds-v3', 'comparator': 'asymptotic-v1', 'scope': 'dcp-cyclic-group-order',
            'model': 'dcp-uniform-clifford-t-bit-operations-v1', 'notation': 'big-o'}
KEYS = ('time', 'classical_space', 'quantum_space')


def mapping(**change):
    spec = {'version': 'structured-metrics-v1', 'path': 'dcp', 'envelope': dict(ENVELOPE), 'value': 'bound',
            'resources': [{'claim': i, 'key': k} for i, k in enumerate(KEYS)]}
    spec.update(change)
    return spec


def opt_in(**change):
    return lambda raw: raw.__setitem__('structured_metrics', mapping(**change))


def finalized(root, intake, *, valid=True):
    initial = pipeline.execute(intake)
    first, _ = judge(intake, initial, verdict(intake, valid=valid))
    result = pipeline.finalize(intake, initial, first, root/'score.json', root/'dossier.json')
    return result, read_json(root/'score.json')


class StructuredMetricsTests(unittest.TestCase):
    def test_accepted_set_publishes_exact_reviewed_envelope(self):
        with candidate(configure=opt_in()) as (root, _, intake):
            result, score = finalized(root, intake)
            self.assertEqual(score['scores'], [1.0])
            self.assertEqual(set(score), set(result['data']['yukon_projection']) | {'metrics'})
            envelope = score['metrics']['dcp']
            self.assertEqual({k: envelope[k] for k in ENVELOPE}, ENVELOPE)
            self.assertEqual(envelope['intake_sha256'], intake['sha256'])
            self.assertEqual(envelope['dossier_sha256'], result['sha256'])
            records = pipeline.accepted_structured_claims(result)
            self.assertEqual(set(envelope['resources']), set(KEYS))
            for record, key in zip(records, KEYS):
                self.assertEqual(envelope['resources'][key], {
                    'statement': record['statement'], 'bound': record['structured']['bound'],
                    'source_sha256': record['source_sha256'], 'evidence': record['evidence']})
            # The dossier is unchanged by the opt-in: metrics are derived from it.
            self.assertNotIn('metrics', result['data']['yukon_projection'])
            self.assertEqual(structured_metrics.metrics(result), score['metrics'])

    def test_rejection_and_opt_out_publish_no_metrics(self):
        with candidate(configure=opt_in()) as (root, _, intake):
            _, score = finalized(root, intake, valid=False)
            self.assertNotIn('metrics', score)
        with candidate() as (root, _, intake):
            _, score = finalized(root, intake)
            self.assertNotIn('metrics', score)

    def test_accepted_set_without_structured_claims_stays_valid_without_metrics(self):
        def plain(manifest):
            for claim in manifest['claims']:
                claim.pop('structured')
        with candidate(change=plain, configure=opt_in()) as (root, _, intake):
            result, score = finalized(root, intake)
            self.assertTrue(score['valid'])
            self.assertNotIn('metrics', score)
            self.assertIsNone(structured_metrics.metrics(result))

    def test_unsatisfied_score_gate_publishes_no_metrics(self):
        with candidate(configure=opt_in()) as (root, _, intake):
            initial = pipeline.execute(intake)
            first, _ = judge(intake, initial, verdict(intake))
            result = pipeline.dossier(intake, initial, first)
            fake = copy.deepcopy(result)
            fake['data']['yukon_projection'] = {'valid': True, 'scores': None}
            self.assertIsNotNone(structured_metrics.metrics(fake))
            # A required score check that did not pass: no score, so no metrics either.
            fake['data']['score_gate'] = {'satisfied': False, 'required': [
                {'check': 'witness', 'declared_input_sha256': None, 'status': 'missing_declaration', 'passing_runs': []}]}
            self.assertIsNone(structured_metrics.metrics(fake))
            # A declared score outside its protected bounds is likewise ineligible.
            fake['data']['score_gate'] = {'satisfied': True, 'required': [], 'bindings': [
                {'objective': 'x', 'status': 'below_minimum'}]}
            self.assertIsNone(structured_metrics.metrics(fake))
            # Score sources with no declared score (a metrics-only edition) stay eligible.
            fake['data']['score_gate']['bindings'][0]['status'] = 'unavailable'
            self.assertIsNotNone(structured_metrics.metrics(fake))

    def test_validity_only_projection_publishes_no_metrics(self):
        with candidate(configure=opt_in()) as (root, effective, intake):
            initial = pipeline.execute(intake)
            first, _ = judge(intake, initial, verdict(intake))
            result = pipeline.dossier(intake, initial, first)
            fake = copy.deepcopy(result)
            fake['data']['yukon_projection'] = {'valid': True, 'reason': 'x'}
            self.assertIsNone(structured_metrics.metrics(fake))
            # Valid unscored (scores: null) still publishes: metrics-only ranking.
            fake['data']['yukon_projection'] = {'valid': True, 'scores': None}
            self.assertEqual(set(structured_metrics.metrics(fake)['dcp']['resources']), set(KEYS))

    def test_contradicting_or_missing_structured_data_fails_closed(self):
        envelope = dict(ENVELOPE, notation='explicit')
        for configure, code in ((opt_in(envelope=envelope), 'envelope_mismatch'),
                                (opt_in(value='missing'), 'claim_missing'),
                                (opt_in(resources=[{'claim': 7, 'key': 'time'}]), 'claim_missing')):
            with self.subTest(code=code), candidate(configure=configure) as (root, _, intake):
                with self.assertRaisesRegex(VerifierError, code):
                    finalized(root, intake)
                self.assertFalse((root/'score.json').exists())
                self.assertFalse((root/'dossier.json').exists())

    def test_review_sees_the_map_and_match_pins_reordered_claims(self):
        def labelled(manifest):
            for claim, key in zip(manifest['claims'], KEYS):
                claim['structured']['resource'] = key
        pinned = [{'claim': i, 'key': k, 'match': {'resource': k}} for i, k in enumerate(KEYS)]
        with candidate(change=labelled, configure=opt_in(resources=pinned)) as (root, _, intake):
            initial = pipeline.execute(intake)
            messages, _, _ = pipeline.review_material(intake, initial)
            self.assertIn('MANDATORY STRUCTURED METRICS MAP', messages[0]['content'])
            self.assertIn('"structured_metrics":{"envelope"', messages[0]['content'])
            _, score = finalized(root, intake)
            self.assertEqual(set(score['metrics']['dcp']['resources']), set(KEYS))

        def swapped(manifest):
            labelled(manifest)
            manifest['claims'][1], manifest['claims'][2] = manifest['claims'][2], manifest['claims'][1]
        with candidate(change=swapped, configure=opt_in(resources=pinned)) as (root, _, intake):
            with self.assertRaisesRegex(VerifierError, 'resource_mismatch'):
                finalized(root, intake)
            self.assertFalse((root/'score.json').exists())
        with candidate(configure=opt_in()) as (root, _, intake):
            messages, _, _ = pipeline.review_material(intake, pipeline.execute(intake))
            self.assertIn('MANDATORY STRUCTURED METRICS MAP', messages[0]['content'])
        with candidate() as (root, _, intake):
            messages, _, _ = pipeline.review_material(intake, pipeline.execute(intake))
            self.assertNotIn('STRUCTURED METRICS MAP', messages[0]['content'])
            self.assertNotIn('"structured_metrics"', ''.join(m['content'] for m in messages))

    def test_closed_protected_configuration(self):
        with example() as (root, _, _):
            raw = read_json(root/'verifier.json')
        with self.assertRaisesRegex(VerifierError, 'require_structured_claims'):
            normalize({**raw, 'structured_metrics': mapping()})
        raw['structured_claims'] = 'atomic-v1'
        normalize({**raw, 'structured_metrics': mapping()})
        bad = [
            mapping(version='structured-metrics-v2'), mapping(path='9bad'), mapping(path='resources'),
            mapping(value='statement'), mapping(envelope={}), mapping(envelope={'dossier_sha256': 'x'}),
            mapping(envelope={'version': 'has space'}), mapping(resources=[]),
            mapping(resources=[{'claim': 0, 'key': 'a'}, {'claim': 0, 'key': 'b'}]),
            mapping(resources=[{'claim': 0, 'key': 'a'}, {'claim': 1, 'key': 'a'}]),
            mapping(resources=[{'claim': -1, 'key': 'a'}]), {**mapping(), 'extra': 1},
            mapping(resources=[{'claim': 0, 'key': 'a', 'match': {}}]),
            mapping(resources=[{'claim': 0, 'key': 'a', 'match': {'bound': 'x'}}]),
            mapping(resources=[{'claim': 0, 'key': 'a', 'match': {'resource': 'has space'}}]),
            mapping(resources=[{'claim': 0, 'key': 'a', 'match': {'resource': 1}}]),
        ]
        for spec in bad:
            with self.subTest(spec=spec), self.assertRaises(VerifierError):
                normalize({**raw, 'structured_metrics': spec})


if __name__ == '__main__':
    unittest.main()
