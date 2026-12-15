"""Legal terms: Part A decides standard or bespoke, and github renders what Legal requires."""
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from llm_verifier import scaffold
from llm_verifier.artifacts import preflight_snapshot
from llm_verifier.cli import main
from llm_verifier.config import load_config
from llm_verifier.errors import VerifierError
from llm_verifier.files import read_json, snapshot
from llm_verifier.jsonutil import digest
from llm_verifier.terms import BEGIN, END, LICENSE_TEXT, PART_A, require_submission_license
from llm_verifier.workflow import prepare
from tests.support import fill_toy

PIN = 'a' * 40
BESPOKE = {'terms': 'bespoke', 'name': 'Toy proof challenge', 'website': 'https://yukon.org/toy-proof',
           'deviations': [{'item': 'thirdParties', 'reason': 'A partner judges winners.'}]}


class LegalTerms(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'challenge'
        self.report = scaffold.initialize(self.root, 'test', 'test-model')
        fill_toy(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def terms(self, value=None, **updates):
        path = self.root / 'challenge-terms.json'
        terms = {**(value if value is not None else json.loads(path.read_text())), **updates}
        path.write_text(json.dumps(terms))
        return terms

    def readme(self):
        return (self.root / 'README.md').read_text()

    def tree(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def refuses(self, code, call=None):
        with self.assertRaisesRegex(VerifierError, code):
            (call or (lambda: scaffold.check(self.root)))()

    def test_an_unfinished_form_is_a_reminder_that_holds_back_only_the_legal_section(self):
        unfinished = ['partA.' + item for item in PART_A] + [
            'name', 'website', 'requirements', 'openSourceComponents', 'verifier', 'prizeAdministrator',
            'promoters', 'yukonPoints']
        self.assertEqual(self.report['legal_terms_pending'], unfinished)
        self.assertFalse(any(e.startswith('challenge-terms.json:') for e in self.report['unfilled']))
        self.assertFalse((self.root / 'submission/LICENSE').exists())
        starter = json.loads((scaffold.TEMPLATES / 'starter/challenge-terms.json').read_text())
        self.assertNotIn('terms', starter)
        self.terms(starter)
        report = scaffold.check(self.root)
        self.assertEqual((report['legal_mode'], report['legal_terms_pending']), (None, unfinished))
        self.assertNotIn('legal_signoff_required', report)
        scaffold.github(self.root, 'owner/verifier', PIN)
        self.assertNotIn(BEGIN, self.readme())
        self.assertFalse((self.root / 'submission/LICENSE').exists())
        self.assertIsNone(scaffold.check(self.root)['legal_mode'])  # no section yet, so nothing is stale
        self.terms({'terms': 'TODO'})
        self.assertEqual(scaffold.check(self.root)['legal_terms_pending'][:3], ['partA', 'name', 'website'])
        # Placeholders in other files still refuse.
        (self.root / 'rules.md').write_bytes((scaffold.TEMPLATES / 'starter/rules.md').read_bytes())
        self.refuses('unfilled_todo: rules.md')

    def test_part_a_decides_the_mode_and_an_explicit_mode_must_agree(self):
        terms = json.loads((self.root / 'challenge-terms.json').read_text())
        del terms['terms']
        self.terms(terms)
        report = scaffold.check(self.root)
        self.assertEqual((report['legal_mode'], report['legal_terms_pending'], report['legal_signoff_required']),
                         ('standard', [], False))
        self.terms(terms, terms='bespoke')
        self.refuses('invalid_challenge_terms: terms')
        self.terms(terms, terms='maybe')
        self.refuses('invalid_challenge_terms: terms')
        bespoke = {**terms, 'partA': {**terms['partA'], 'thirdParties': False}}
        self.terms(bespoke)
        self.assertEqual(scaffold.check(self.root)['legal_terms_pending'], ['deviations.thirdParties'])
        self.terms(bespoke, deviations=[{'item': 'thirdParties', 'reason': 'A partner judges winners.'}])
        report = scaffold.check(self.root)
        self.assertEqual((report['legal_mode'], report['legal_terms_pending'], report['legal_signoff_required']),
                         ('bespoke', [], True))
        # A bespoke form needs no standard facts, so their placeholders are not unfinished answers.
        self.terms({**bespoke, 'verifier': 'TODO: Third-Party Verifier name, or none'},
                   deviations=[{'item': 'thirdParties', 'reason': 'A partner judges winners.'}])
        self.assertEqual(scaffold.check(self.root)['legal_mode'], 'bespoke')

    def test_standard_requires_every_part_a_answer_and_field(self):
        terms = json.loads((self.root / 'challenge-terms.json').read_text())
        self.terms(partA={**terms['partA'], 'licensing': False})
        self.refuses('standard_terms_require_part_a: licensing')
        self.terms(partA={**terms['partA'], 'licensing': None})
        self.assertEqual(scaffold.check(self.root)['legal_terms_pending'], ['partA.licensing'])
        self.terms(partA={**terms['partA'], 'licensing': 'yes'})
        self.refuses('invalid_challenge_terms: partA.licensing')
        self.terms(terms, deviations=[{'item': 'licensing', 'reason': 'x'}])
        self.refuses('invalid_challenge_terms: deviations')
        self.terms(terms, extra='x')
        self.refuses('object_fields')
        del terms['verifier']
        self.terms(terms)
        self.assertEqual(scaffold.check(self.root)['legal_terms_pending'], ['verifier'])
        for field, value in (('name', 'two\nlines'), ('website', 'https://example.com/toy'),
                             ('promoters', 'none'), ('yukonPoints', 'yes')):
            self.terms({**terms, 'verifier': 'none', field: value})
            self.refuses('invalid_challenge_terms: ' + field)

    def test_website_accepts_the_www_address(self):
        self.terms(website='https://www.yukon.org/toy-proof')
        scaffold.check(self.root)
        self.terms(website='https://www.yukon.org.evil/toy-proof')
        self.refuses('invalid_challenge_terms: website')

    def test_bespoke_requires_deviations_that_match_part_a(self):
        self.terms({**BESPOKE, 'deviations': []})
        self.assertEqual(scaffold.check(self.root)['legal_terms_pending'], ['deviations'])
        self.terms({**BESPOKE, 'deviations': [{'item': 'item9', 'reason': 'x'}]})
        self.refuses('invalid_challenge_terms: deviations')
        answers = dict.fromkeys(PART_A, True)
        self.terms({**BESPOKE, 'partA': answers})
        self.refuses('invalid_challenge_terms: terms')
        self.terms({**BESPOKE, 'partA': {**answers, 'thirdParties': False}})
        self.assertTrue(scaffold.check(self.root)['legal_signoff_required'])

    def test_standard_github_renders_terms_license_and_notice_idempotently(self):
        (self.root / 'README.md').write_text('# Toy\r\nAuthor intro.\r\n')
        scaffold.github(self.root, 'owner/verifier', PIN)
        readme = self.readme()
        self.assertTrue((self.root / 'README.md').read_bytes().startswith(b'# Toy\r\nAuthor intro.\r\n'))
        block = readme[readme.index(BEGIN):readme.index(END)]
        self.assertIn('## Challenge Terms\n\n(incorporated into the Yukon Standard Challenges Terms of Service)\n', block)
        numbered = [line for line in block.splitlines() if line[:1].isdigit()]
        self.assertEqual([line.split('.')[0] for line in numbered], [str(n) for n in range(1, 13)])
        for expected in ('1. Challenge name: Toy proof challenge',
                         '2. Challenge website: https://yukon.org/toy-proof',
                         '4. Modifiable surface (files participants may edit): `submission/`',
                         '5. Evaluation, scoring and promotion rules (how submissions are checked, what the '
                         'score is, what promotes to main): see [rules.md](rules.md)',
                         '7. Third-party open-source components in the repository (license manifest, or "none"): none',
                         '8. Third-Party Verifier (name, or "none"): none',
                         '11. Rewards (Yukon Points under the Points Reward Rules: yes/no; third-party awards per '
                         'item 9; or "none"): Yukon Points under the Points Reward Rules: yes',
                         '12. Governing Terms of Service and Privacy Policy: [Terms of Service]'
                         '(https://yukon.org/standard-challenges/terms) and [Privacy Policy]'
                         '(https://yukon.org/standard-challenges/privacy)'):
            self.assertIn(expected + '\n', block)
        self.assertIn('## Submission License\n\nAll submissions to this challenge, including submissions that are '
                      'not promoted or that fail verification, are licensed under the [Apache License 2.0]', block)
        self.assertIn(' Third-party components listed in Section 7 of the Challenge Terms remain under their '
                      'own licenses.\n', block)
        self.assertNotIn('127.0.0.1', block)
        self.assertEqual((self.root / 'submission/LICENSE').read_bytes(), LICENSE_TEXT.read_bytes())
        self.assertIs(scaffold.check(self.root)['legal_signoff_required'], False)
        (self.root / 'README.md').write_text(self.readme() + '\nAuthor outro.\n')
        stable = self.tree()
        scaffold.github(self.root, 'owner/verifier', PIN)
        self.assertEqual(stable, self.tree())

    def test_parties_in_items_8_to_10_need_signoff_but_open_source_does_not(self):
        components = [{'name': 'numlib 2.1', 'license': 'MIT'}]
        self.terms(openSourceComponents=components)
        scaffold.github(self.root, 'owner/verifier', PIN)
        self.assertIs(scaffold.check(self.root)['legal_signoff_required'], False)
        self.assertIn('or "none"): numlib 2.1 (MIT)\n', self.readme())
        self.assertEqual(self.readme().count('numlib 2.1'), 1)
        for updates, line in (({'verifier': 'Acme Labs'}, '8. Third-Party Verifier (name, or "none"): Acme Labs'),
                              ({'prizeAdministrator': {'name': 'Prize Co', 'program': 'Grand Prize'}},
                               'or "none"): Prize Co (Grand Prize)'),
                              ({'promoters': ['Promo DAO']}, 'Sponsor/Promoters (names, or "none"): Promo DAO')):
            self.terms(**{'verifier': 'none', 'prizeAdministrator': 'none', 'promoters': [], **updates})
            scaffold.github(self.root, 'owner/verifier', PIN)
            self.assertIn(line, self.readme())
            self.assertIs(scaffold.check(self.root)['legal_signoff_required'], True)
            rewards = self.readme().split('\n11. ')[1].split('\n')[0].split('or "none"): ')[1]
            self.assertEqual('third-party awards per item 9' in rewards, 'prizeAdministrator' in updates)

    def test_check_refuses_hand_edited_missing_or_stale_blocks(self):
        scaffold.github(self.root, 'owner/verifier', PIN)
        generated = self.readme()
        (self.root / 'README.md').write_text(generated.replace('Third-Party Verifier (name, or "none"): none',
                                                               'Third-Party Verifier (name, or "none"): Acme'))
        self.refuses('stale_legal_run_github_command')
        (self.root / 'README.md').write_text(generated[:generated.index(BEGIN)])
        self.refuses('stale_legal_run_github_command')
        (self.root / 'README.md').write_text(generated)
        self.terms(name='Renamed challenge')
        self.refuses('stale_legal_run_github_command')
        (self.root / 'README.md').write_text(generated + '\n' + BEGIN + '\n')
        before = self.tree()
        self.refuses('ambiguous_legal_block: README.md', lambda: scaffold.github(self.root, 'owner/verifier', PIN))
        self.assertEqual(before, self.tree())

    def test_switching_modes_replaces_the_block_and_bespoke_never_points_at_standard(self):
        scaffold.github(self.root, 'owner/verifier', PIN)
        standard = self.terms()
        self.terms({**BESPOKE, 'partA': {**standard['partA'], 'thirdParties': False}})
        self.assertEqual(scaffold.github(self.root, 'owner/verifier', PIN)['removed'], ['submission/LICENSE'])
        self.assertFalse((self.root / 'submission/LICENSE').exists())
        (self.root / 'submission/LICENSE').write_bytes(LICENSE_TEXT.read_bytes() + b'\nAlso MIT.\n')
        self.assertNotIn('removed', scaffold.github(self.root, 'owner/verifier', PIN))
        self.assertTrue((self.root / 'submission/LICENSE').read_bytes().endswith(b'Also MIT.\n'))
        readme = self.readme()
        self.assertIn('- [Terms of Service](https://yukon.org/toy-proof/terms)\n'
                      '- [Privacy Policy](https://yukon.org/toy-proof/privacy)', readme)
        self.assertNotIn('Challenge Terms', readme)
        self.assertNotIn('standard-challenges', readme)
        self.assertEqual(readme.count(BEGIN), 1)
        self.assertTrue(scaffold.check(self.root)['legal_signoff_required'])
        (self.root / 'docs/submission').mkdir(parents=True)
        (self.root / 'docs/submission/notes.md').write_text('')
        for name, text in (('rules.md', 'See https://yukon.org/standard-challenges/terms.\n'),
                           ('AGENTS.md', '\n## Challenge Terms\n'),
                           ('docs/submission/notes.md', 'https://yukon.org/standard-challenges/privacy\n')):
            original = (self.root / name).read_text()
            (self.root / name).write_text(original + text)
            self.refuses('standard_terms_in_bespoke_repo: ' + name)
            (self.root / name).write_text(original)
        self.terms(standard)
        scaffold.github(self.root, 'owner/verifier', PIN)
        self.assertIn('## Challenge Terms', self.readme())
        self.assertNotIn('toy-proof/terms', self.readme())
        self.assertTrue(scaffold.check(self.root)['valid'])

    def test_existing_challenge_adopts_by_adding_the_file_and_rerunning_github(self):
        (self.root / 'challenge-terms.json').unlink()
        scaffold.github(self.root, 'owner/verifier', PIN)
        self.assertFalse((self.root / 'submission/LICENSE').exists())
        self.assertNotIn(BEGIN, self.readme())
        self.assertNotIn('legal_signoff_required', scaffold.check(self.root))
        self.terms(json.loads((Path(__file__).parent / 'fixtures/toy-starter/challenge-terms.json').read_text()))
        self.refuses('submission_license_missing')
        report = scaffold.github(self.root, 'owner/verifier', PIN)
        self.assertIn('submission/LICENSE', report['files'])
        self.assertIn(BEGIN, self.readme())
        self.assertTrue(scaffold.check(self.root)['valid'])

    def intake(self, *extra):
        out = Path(self.tmp.name) / 'intake.json'
        out.unlink(missing_ok=True)
        code = main(['intake', '--root', str(self.root), '--out', str(out), *extra])
        return code, read_json(out) if code == 0 else None

    def test_standard_snapshots_leave_out_an_unchanged_license(self):
        scaffold.github(self.root, 'owner/verifier', PIN)
        config = json.loads((self.root / 'verifier.json').read_text())
        files = len([p for p in (self.root / 'submission').rglob('*') if p.is_file()]) - 1
        config['limits']['max_files'] = files
        (self.root / 'verifier.json').write_text(json.dumps(config))
        self.assertEqual(main(['preflight', '--root', str(self.root)]), 0)
        code, intake = self.intake()
        self.assertEqual(code, 0)
        self.assertNotIn('LICENSE', intake['data']['files'])
        self.assertEqual(len(intake['data']['files']), files)

    def test_other_challenges_keep_an_apache_license_in_their_snapshot(self):
        (self.root / 'submission/LICENSE').write_bytes(LICENSE_TEXT.read_bytes())
        limits = load_config(self.root, 'verifier.json', 'submission')['config']['limits']
        unchanged = snapshot(self.root / 'submission', limits)  # the snapshot master takes
        self.assertIn('LICENSE', unchanged)
        for terms in (None, {**BESPOKE, 'partA': {**self.terms()['partA'], 'thirdParties': False}}):
            if terms is None:
                (self.root / 'challenge-terms.json').unlink()
            else:
                self.terms(terms)
            code, intake = self.intake()
            self.assertEqual(code, 0)
            self.assertEqual(intake['data']['files'], unchanged)
            self.assertEqual(intake['bindings']['submission'], digest(unchanged))

    def test_standard_challenge_refuses_a_changed_or_deleted_license_at_check_and_intake(self):
        scaffold.github(self.root, 'owner/verifier', PIN)
        license_path = self.root / 'submission/LICENSE'
        candidate = self.root / 'submission'
        self.assertEqual(self.intake()[0], 0)
        license_path.write_bytes(license_path.read_bytes() + b'\nMy own terms.\n')
        self.assertEqual(self.intake()[0], 2)
        self.refuses('submission_license_modified')
        self.refuses('submission_license_modified', lambda: require_submission_license(self.root, candidate))
        license_path.unlink()
        self.assertEqual(self.intake()[0], 2)
        self.refuses('submission_license_missing')
        self.refuses('submission_license_missing', lambda: require_submission_license(self.root, candidate))
        self.terms({**BESPOKE, 'partA': {**self.terms()['partA'], 'thirdParties': False}})
        self.assertIs(require_submission_license(self.root, candidate), False)
        self.assertEqual(self.intake()[0], 0)
        # A Part A standard form that stops validating fails closed instead of dropping the rule.
        terms = json.loads((self.root / 'challenge-terms.json').read_text())
        self.terms({k: v for k, v in terms.items() if k not in ('terms', 'deviations')},
                   partA=dict.fromkeys(PART_A, True), website='https://example.com/toy')
        self.refuses('invalid_challenge_terms: website', lambda: require_submission_license(self.root, candidate))
        self.assertEqual(self.intake()[0], 2)

    def test_a_selected_candidate_needs_its_own_unchanged_license(self):
        scaffold.github(self.root, 'owner/verifier', PIN)
        shutil.copytree(self.root / 'submission', self.root / 'submissions/candidate')
        config = json.loads((self.root / 'verifier.json').read_text())
        config['submission_selector'] = {'path': 'selected.txt', 'directory': 'submissions'}
        (self.root / 'verifier.json').write_text(json.dumps(config))
        (self.root / 'selected.txt').write_text('submissions/candidate\n')
        (self.root / '.github/workflows/verify.yml').write_text('fixture')
        hosted = SimpleNamespace(checkout=self.root, verifier_checkout=self.root, candidate_revision='a' * 40,
                                 verifier_revision='b' * 40, root_dir='.', submission='submission',
                                 score_path='.yukon/score.json', config='verifier.json', evaluation=None,
                                 accepted_results_context=None, out=Path(self.tmp.name) / 'hosted.json', run_id='1:1')
        selected = ['--submission', 'submissions/candidate']
        candidate = self.root / 'submissions/candidate/LICENSE'
        candidate.write_bytes(b'All rights reserved.\n')
        self.assertEqual(main(['preflight', '--root', str(self.root), *selected]), 2)
        self.assertEqual(self.intake(*selected)[0], 2)
        with patch('llm_verifier.workflow.checkout_revision'):
            self.refuses('submission_license_modified', lambda: prepare(hosted))
        candidate.write_bytes(LICENSE_TEXT.read_bytes())
        self.assertEqual(main(['preflight', '--root', str(self.root), *selected]), 0)
        self.assertEqual(self.intake(*selected)[0], 0)
        with patch('llm_verifier.workflow.checkout_revision'):
            self.assertNotIn('LICENSE', prepare(hosted)['data']['files'])


class LegalDerivation(unittest.TestCase):
    def test_rederivation_omits_the_notice_only_for_standard_challenges(self):
        from tests.derivation_support import case, prepare as derive
        with case() as fixture:
            root = fixture['root']
            (root / 'submission/LICENSE').write_bytes(LICENSE_TEXT.read_bytes())
            with self.assertRaisesRegex(VerifierError, 'derivation_changed_candidate'):
                derive(fixture)
            # Only a complete standard form makes the challenge standard.
            (root / 'challenge-terms.json').write_text(json.dumps({'terms': 'standard'}))
            with self.assertRaisesRegex(VerifierError, 'derivation_changed_candidate'):
                derive(fixture)
            shutil.copyfile(Path(__file__).parent / 'fixtures/toy-starter/challenge-terms.json',
                            root / 'challenge-terms.json')
            derive(fixture)

if __name__ == '__main__':
    unittest.main()
