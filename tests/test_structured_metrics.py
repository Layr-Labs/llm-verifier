"""Opt-in score-artifact metrics from accepted structured claims; HTTP is mocked."""
import contextlib
import copy
import io
import itertools
import os
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from llm_verifier import pipeline, structured_metrics, workflow
from llm_verifier.artifacts import intake_snapshot, preflight_snapshot, verify_intake
from llm_verifier.cli import main
from llm_verifier.config import normalize
from llm_verifier.errors import VerifierError
from llm_verifier.evidence import policy_for
from llm_verifier.files import read_json
from llm_verifier.jsonutil import canonical, digest, loads
from tests.support import REPO, example, reseal
from tests.test_prior_results import CONTEXT
from tests.test_structured_claims import candidate, judge, verdict

ENVELOPE = {'version': 'dcp-bounds-v3', 'comparator': 'asymptotic-v1', 'scope': 'dcp-cyclic-group-order',
            'model': 'dcp-uniform-clifford-t-bit-operations-v1', 'notation': 'big-o'}
KEYS = ('time', 'classical_space', 'quantum_space')
PINNED = [{'claim': i, 'key': k, 'match': {'resource': k}} for i, k in enumerate(KEYS)]


def mapping(**change):
    spec = {'version': 'structured-metrics-v1', 'path': 'dcp', 'envelope': dict(ENVELOPE), 'value': 'bound',
            'resources': [{'claim': i, 'key': k} for i, k in enumerate(KEYS)]}
    spec.update(change)
    return spec


def opt_in(**change):
    return lambda raw: raw.__setitem__('structured_metrics', mapping(**change))


def labelled(manifest):
    for claim, key in zip(manifest['claims'], KEYS):
        claim['structured']['resource'] = key


def swapped(manifest):
    labelled(manifest)
    manifest['claims'][1], manifest['claims'][2] = manifest['claims'][2], manifest['claims'][1]


def unstructured(index):
    return lambda manifest: manifest['claims'][index].pop('structured')


def notation(manifest):
    manifest['claims'][0]['structured']['notation'] = 'explicit'


# Sets the protected map can never publish: (change, configure, code, claim index).
UNPUBLISHABLE = {
    'partially_structured': (unstructured(2), opt_in(), 'claim_missing', 2),
    'missing_value': (None, opt_in(value='missing'), 'claim_missing', 0),
    'missing_claim': (None, opt_in(resources=[{'claim': 7, 'key': 'time'}]), 'claim_missing', 7),
    'claim_contradicts_envelope': (notation, opt_in(), 'envelope_mismatch', 0),
    'envelope_contradicts_claims': (None, opt_in(envelope=dict(ENVELOPE, notation='explicit')), 'envelope_mismatch', 0),
    'reordered': (swapped, opt_in(resources=PINNED), 'resource_mismatch', 1),
    'unlabelled': (None, opt_in(resources=PINNED), 'resource_mismatch', 0),
}


def policies():
    with example() as (root, _, _):
        return read_json(root/'verifier.json')['policies']


def conforms(schema, value, root):
    """The standard 2020-12 keywords config.schema.json uses here, and no others.

    Patterns use ECMA-262 semantics: an unanchored search where `$` is the very
    end, unlike Python's `$`, which also matches before a final newline.
    """
    for word, arg in schema.items():
        if word == '$ref':
            target = root
            for part in arg.removeprefix('#/').split('/'):
                target = target[part]
            ok = conforms(target, value, root)
        elif word == 'type':
            ok = {'object': dict, 'array': list, 'string': str, 'integer': int}[arg] is type(value)
        elif word == 'const':
            ok = type(value) is type(arg) and value == arg
        elif word == 'enum':
            ok = any(type(value) is type(v) and value == v for v in arg)
        elif word == 'not':
            ok = not conforms(arg, value, root)
        elif word == 'pattern':
            ok = type(value) is not str or re.search(arg.removesuffix('$') + r'\Z', value) is not None
        elif word in ('minimum', 'maximum'):
            ok = type(value) is not int or (value >= arg if word == 'minimum' else value <= arg)
        elif word in ('minProperties', 'maxProperties', 'minItems', 'maxItems'):
            ok = type(value) is not ({'P': dict, 'I': list}[word[3]]) or (
                len(value) >= arg if word.startswith('min') else len(value) <= arg)
        elif word == 'required':
            ok = type(value) is not dict or set(arg) <= value.keys()
        elif word == 'properties':
            ok = type(value) is not dict or all(conforms(arg[k], v, root) for k, v in value.items() if k in arg)
        elif word == 'additionalProperties':
            known = schema.get('properties', {})
            extra = [v for k, v in value.items() if k not in known] if type(value) is dict else []
            ok = not extra if arg is False else all(conforms(arg, v, root) for v in extra)
        elif word == 'propertyNames':
            ok = type(value) is not dict or all(conforms(arg, k, root) for k in value)
        elif word == 'items':
            ok = type(value) is not list or all(conforms(arg, v, root) for v in value)
        elif word == 'description':
            ok = True
        else:
            raise AssertionError('unsupported schema keyword ' + word)
        if not ok:
            return False
    return True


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
            # The real prompt, not just the scripted verdict: the map is shown but,
            # with no structured claim, is explicitly not a reason to reject.
            messages, _, _ = pipeline.review_material(intake, pipeline.execute(intake))
            system, user = messages[0]['content'], messages[1]['content']
            # Scope every check to the map's own section: earlier instructions use similar phrases.
            start = system.index(structured_metrics.REVIEW_INSTRUCTIONS)
            end = start + len(structured_metrics.REVIEW_INSTRUCTIONS)
            section = system[start:end]
            exemption = ('The requirements of this structured metrics map apply only when at least one\n'
                         'original claim carries a structured object. If none does, this map publishes\n'
                         'nothing and is not by itself a reason to reject; review the claims under the\n'
                         'protected rules as usual.\n')
            self.assertTrue(section.startswith('MANDATORY STRUCTURED METRICS MAP structured-metrics-v1.\n' + exemption))
            self.assertLess(section.index(exemption), section.index('valid=true additionally attests'))
            self.assertLess(section.index(exemption), section.index('reject the original\nclaim set'))
            self.assertNotIn('Everything below', section)
            # The protected configuration and shared evidence policy follow, outside the exemption.
            config = intake['data']['effective']['config']
            self.assertEqual(system.index('\nProtected organizer configuration:\n', end), end)
            self.assertTrue(system.endswith('\n' + policy_for(config)))
            self.assertGreater(system.rindex(policy_for(config)), end)
            self.assertIn('"structured_metrics":{"envelope"', system)
            self.assertIn('"structured_claims_sha256":"' + digest([]) + '"', system)
            self.assertIn('"structured_claims":[]', user)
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

    def test_unpublishable_sets_are_refused_at_admission_before_any_work(self):
        for name, (change, configure, code, index) in UNPUBLISHABLE.items():
            reason = rf'^structured_metrics_{code} at claims\[{index}\]$'
            with self.subTest(case=name), candidate(change=change, configure=configure, admit=False) as (root, effective, _), \
                    patch.dict(os.environ), patch('llm_verifier.accepted.resolve') as resolver, \
                    patch('llm_verifier.runner.DockerRunner.run') as runner, \
                    patch('llm_verifier.provider.HttpTransport.request') as model, \
                    patch('llm_verifier.simulation.ScriptedRunner.run') as scripted_runner, \
                    patch('llm_verifier.simulation.ScriptedProvider.review') as scripted_review:
                os.environ.pop('YUKON_EVALUATION', None); os.environ.pop('YUKON_ACCEPTED_RESULTS', None)
                # Local preflight, `llm-verifier check` and every intake share one gate.
                for action in (lambda: preflight_snapshot(effective, root/'submission'),
                               lambda: intake_snapshot(effective, root/'submission'),
                               lambda: intake_snapshot(effective, root/'submission', simulation=True)):
                    with self.assertRaisesRegex(VerifierError, reason):
                        action()
                for command in ('preflight', 'intake', 'simulate'):
                    target = root/'out.json'; target.write_text('stale')
                    argv = [command, '--root', str(root)]
                    if command != 'preflight':
                        argv += ['--out', str(target)]
                    if command == 'simulate':
                        argv += ['--script', str(root/'simulation.json')]
                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(main(argv), 2)
                    self.assertEqual(stderr.getvalue(), f'llm-verifier: structured_metrics_{code} at claims[{index}]\n')
                    self.assertEqual(target.exists(), command == 'preflight')
                # The hosted workflow's intake, before any accepted-results lookup.
                args = SimpleNamespace(checkout=root, verifier_checkout=REPO, candidate_revision='a'*40,
                                       verifier_revision='b'*40, root_dir='.', config='verifier.json',
                                       submission='submission', score_path='.yukon/score.json',
                                       out=root/'intake.json', run_id='123:2', evaluation=None,
                                       accepted_results_context=canonical(CONTEXT).decode())
                with patch('llm_verifier.workflow.checkout_revision'), self.assertRaisesRegex(VerifierError, reason):
                    workflow.prepare(args)
                self.assertFalse((root/'intake.json').exists())
                for mock in (resolver, runner, model, scripted_runner, scripted_review):
                    mock.assert_not_called()

    def test_finalization_backstop_still_fails_closed(self):
        # Bypass admission (as for an intake sealed by another gate) to reach finalize.
        for name in ('partially_structured', 'claim_contradicts_envelope', 'reordered', 'missing_claim'):
            change, configure, code, _ = UNPUBLISHABLE[name]
            with self.subTest(case=name), patch('llm_verifier.submission.validate_metric_claims'), \
                    candidate(change=change, configure=configure) as (root, _, intake):
                with self.assertRaisesRegex(VerifierError, code):
                    finalized(root, intake)
                self.assertFalse((root/'score.json').exists())
                self.assertFalse((root/'dossier.json').exists())

    def test_resealed_intake_cannot_skip_admission(self):
        with candidate(configure=opt_in()) as (root, _, good):
            changed = copy.deepcopy(good)
            changed['data']['effective']['config']['structured_metrics']['envelope']['notation'] = 'explicit'
            changed['bindings']['config'] = digest(changed['data']['effective'])
            changed = reseal(changed)
            with patch('llm_verifier.runner.DockerRunner.run') as runner, \
                    patch('llm_verifier.provider.HttpTransport.request') as model:
                for action in (lambda: verify_intake(changed), lambda: pipeline.execute(changed),
                               lambda: workflow.prepare_runtime(changed)):
                    with self.assertRaisesRegex(VerifierError, r'^structured_metrics_envelope_mismatch at claims\[0\]$'):
                        action()
                runner.assert_not_called(); model.assert_not_called()

    def test_admission_keeps_opt_out_and_unmapped_claims(self):
        def extra(manifest):
            manifest['claims'].append({'statement': 'An unrelated structured lemma.', 'evidence': ['proof.md'],
                                       'structured': {'version': 'other-v1', 'notation': 'prose'}})
        # Without the opt-in, the same claim data is ordinary structured data.
        for change in (notation, swapped, unstructured(2)):
            with self.subTest(change=change.__name__), candidate(change=change) as (root, _, intake):
                _, score = finalized(root, intake)
                self.assertTrue(score['valid'])
                self.assertNotIn('metrics', score)
        # The envelope constrains mapped claims only.
        with candidate(change=extra, configure=opt_in()) as (root, _, intake):
            _, score = finalized(root, intake)
            self.assertEqual(set(score['metrics']['dcp']['resources']), set(KEYS))
        # A match repeating an envelope value is redundant and still publishes.
        overlap = [{'claim': i, 'key': k, 'match': {'notation': 'big-o'}} for i, k in enumerate(KEYS)]
        with candidate(configure=opt_in(resources=overlap)) as (root, _, intake):
            _, score = finalized(root, intake)
            self.assertEqual(set(score['metrics']['dcp']['resources']), set(KEYS))

    def test_real_score_only_and_validity_only_projections(self):
        for fields, expected in (({'scores': True, 'validity': False}, {'scores', 'metrics'}),
                                 ({'scores': False, 'validity': True}, {'valid', 'reason'}),
                                 ({'scores': True, 'validity': True}, {'valid', 'scores', 'reason', 'metrics'})):
            evaluation = {'policies': policies(), 'fields': fields}
            with self.subTest(fields=fields), candidate(configure=opt_in(), evaluation=evaluation) as (root, _, intake):
                result, score = finalized(root, intake)
                self.assertEqual(set(score), expected)
                if 'metrics' in expected:
                    self.assertEqual(score['metrics'], structured_metrics.metrics(result))

    def test_review_sees_the_map_and_match_pins_reordered_claims(self):
        with candidate(change=labelled, configure=opt_in(resources=PINNED)) as (root, _, intake):
            initial = pipeline.execute(intake)
            messages, _, _ = pipeline.review_material(intake, initial)
            self.assertIn('MANDATORY STRUCTURED METRICS MAP', messages[0]['content'])
            self.assertIn('"structured_metrics":{"envelope"', messages[0]['content'])
            _, score = finalized(root, intake)
            self.assertEqual(set(score['metrics']['dcp']['resources']), set(KEYS))
        # A reordered set never reaches review; see the admission test for the reason.
        with self.assertRaisesRegex(VerifierError, r'resource_mismatch at claims\[1\]'), \
                candidate(change=swapped, configure=opt_in(resources=PINNED)):
            pass
        with candidate(configure=opt_in()) as (root, _, intake):
            messages, _, _ = pipeline.review_material(intake, pipeline.execute(intake))
            self.assertIn('MANDATORY STRUCTURED METRICS MAP', messages[0]['content'])
            self.assertIn(structured_metrics.REVIEW_INSTRUCTIONS, messages[0]['content'])
            self.assertIn("structured object gives any\nenvelope field a value other than the protected envelope's",
                          messages[0]['content'])
            # Structured claims are present, so the full map requirements apply.
            self.assertEqual(len(loads(messages[1]['content'].split('\n', 1)[1])['structured_claims']), 3)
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
            mapping(resources=[{'claim': 32, 'key': 'a'}]), mapping(resources=[{'claim': True, 'key': 'a'}]),
            mapping(value='resources'), mapping(value='evidence'), mapping(envelope={'resources': 'x'}),
            mapping(resources=[{'claim': 0, 'key': '__proto__'}]),
            mapping(resources=[{'claim': 0, 'key': 'a', 'match': {'constructor': 'x'}}]),
        ]
        for spec in bad:
            with self.subTest(spec=spec), self.assertRaises(VerifierError):
                normalize({**raw, 'structured_metrics': spec})
        # A match the envelope contradicts could never be met; repeating its value is redundant but allowed.
        with self.assertRaisesRegex(VerifierError, '^structured_metrics_match_envelope_conflict$'):
            normalize({**raw, 'structured_metrics': mapping(resources=[{'claim': 0, 'key': 'a', 'match': {'notation': 'explicit'}}])})
        normalize({**raw, 'structured_metrics': mapping(resources=[{'claim': 0, 'key': 'a', 'match': {'notation': 'big-o'}}])})
        # Submissions carry at most 32 claims, so 31 is the last reachable index.
        normalize({**raw, 'structured_metrics': mapping(resources=[{'claim': 31, 'key': 'a'}])})

    def test_schema_matches_runtime_except_documented_relational_rules(self):
        schema = read_json(REPO/'docs/config.schema.json')
        section = schema['properties']['structured_metrics']
        self.assertIn('structured_metrics', schema['properties'])
        defs = schema['$defs']['metricKey']
        self.assertEqual(defs['pattern'], '^' + structured_metrics.KEY.pattern + '$')
        self.assertEqual(set(defs['not']['enum']), structured_metrics.RESERVED)
        self.assertEqual(set(section['properties']['value']['not']['enum']), structured_metrics.RECORD_FIELDS)
        claim = section['properties']['resources']['items']['properties']['claim']
        self.assertEqual((claim['minimum'], claim['maximum']), (0, structured_metrics.MAX_CLAIM))
        with example() as (root, _, _):
            raw = read_json(root/'verifier.json')
        raw['structured_claims'] = 'atomic-v1'
        keys = ['a', 'Z9_', 'k' * 64, 'k' * 65, '', '9a', '_a', 'a-b', 'a\n', 'bound', 'statement', 'source_sha256',
                'evidence', 'resource', *sorted(structured_metrics.RESERVED), 1, None]
        labels = ['x', '9', 'a.b:c-d', 'l' * 160, 'l' * 161, '-a', '.a', 'a b', 'a\n', '', 1, None, ['x']]
        resource = {'claim': 0, 'key': 'a'}
        cases = [None, [], {**mapping(), 'extra': 1}, {k: v for k, v in mapping().items() if k != 'resources'},
                 mapping(version='structured-metrics-v2'), mapping(version=1)]
        cases += [mapping(path=k) for k in keys] + [mapping(value=k) for k in keys]
        cases += [mapping(envelope={k: 'x'}) for k in keys if type(k) is str]
        cases += [mapping(envelope={'version': v}) for v in labels]
        cases += [mapping(envelope={f'e{i}': 'x' for i in range(n)}) for n in (0, 1, 16, 17)] + [mapping(envelope=[])]
        cases += [mapping(resources=[{'claim': c, 'key': 'a'}]) for c in (-1, 0, 31, 32, 255, True, '0', None)]
        cases += [mapping(resources=[{'claim': 0, 'key': k}]) for k in keys]
        cases += [mapping(resources=[{'claim': i, 'key': f'k{i}'} for i in range(n)]) for n in (0, 1, 16, 17)]
        cases += [mapping(resources=[1]), mapping(resources={}), mapping(resources=[{'claim': 0}]),
                  mapping(resources=[{**resource, 'extra': 1}])]
        cases += [mapping(resources=[{**resource, 'match': {k: 'x'}}]) for k in keys if type(k) is str]
        cases += [mapping(resources=[{**resource, 'match': {'resource': v}}]) for v in labels]
        cases += [mapping(resources=[{**resource, 'match': {f'm{i}': 'x' for i in range(n)}}]) for n in (0, 1, 8, 9)]
        cases += [mapping(resources=[{**resource, 'match': []}])]
        # Overlap with the envelope at the same value is accepted by both.
        cases += [mapping(resources=[{**resource, 'match': {'notation': 'big-o', 'resource': 'x'}}])]
        # Relations between fields that standard JSON Schema cannot express; the
        # schema descriptions name them and llm_verifier.structured_metrics enforces them.
        relational = [mapping(resources=[{**resource, 'match': {'bound': 'x'}}]),
                      mapping(value='resource', resources=[{**resource, 'match': {'resource': 'x'}}]),
                      mapping(resources=[{**resource, 'match': {'notation': 'explicit'}}]),
                      mapping(resources=[{**resource, 'match': {'resource': 'x', 'version': 'other-v1'}}]),
                      mapping(resources=[{'claim': 0, 'key': 'a'}, {'claim': 0, 'key': 'b'}]),
                      mapping(resources=[{'claim': 0, 'key': 'a'}, {'claim': 1, 'key': 'a'}])]
        accepted = rejected = 0
        for spec in itertools.chain(cases, relational):
            try:
                normalize({**raw, 'structured_metrics': spec})
                runtime = True
            except VerifierError:
                runtime = False
            with self.subTest(spec=spec):
                self.assertEqual(conforms(section, spec, schema), runtime or spec in relational)
                if spec in relational:
                    self.assertFalse(runtime)
            accepted += runtime; rejected += not runtime
        self.assertGreater(accepted, 30); self.assertGreater(rejected, 60)
        for words in ('distinct resource claims', 'distinct resource keys', 'same name as value',
                      'also in envelope with a different value'):
            self.assertIn(words, section['description'])


if __name__ == '__main__':
    unittest.main()
