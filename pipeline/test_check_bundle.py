"""Specs for pipeline/checks/bundle.py: the manifest covers the route's agents, skills and prompts, and a bundled file
holds no secret, key path, home path or owner-routing text. Each spec runs the check as a command; no home, no network."""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(HERE, 'checks', 'bundle.py')
SIGNER_SHA256 = '06c31cdaf0fadc1c7c33cf708abe8ddd1616dfe8ff08e26098a467ca72794bf6'
REVIEW = 'default_agent = "outside"\nrebase_agent = "outside"\nplan_reviewers = ["outside"]\nsigners = ["signer"]\n'
EXT = {'name': 'guard', 'kind': 'extension', 'source': 'extensions/guard.ts', 'targets': {'pi': '~/.pi/guard.ts'}}
GUARDS = ('factory-home-guard', 'live-checkout-guard')  # the bundled Pi guards, extensions/<name>.ts
ROLES = ('factory-reviewer', 'factory-plan-reviewer')  # the bundled review roles, agents/<name>.md


def run(*args):
    done = subprocess.run([sys.executable, '-I', '-B', TOOL, *args], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout, done.stderr


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.manifest = {'schema': 'software-factory-bundle-v1', 'files': [
            {'name': 'signer', 'kind': 'agent', 'source': 'agents/signer.md', 'targets': {'pi': '~/.pi/s.md'}},
            {'name': 'the-skill', 'kind': 'skill', 'source': 'SKILL.md', 'targets': {'pi': '~/.pi/K.md'}}],
            'external': [{'name': 'outside', 'kind': 'agent', 'reason': 'holds project text'}]}
        self.put('templates/pi/agents/signer.md', 'Run one command and print its output.\n')
        self.put('templates/pi/SKILL.md', 'Run the command.\n')
        self.profile(REVIEW)

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)

    def profile(self, review):
        self.put('factory.toml', '[review]\n' + review)

    def check(self, code=1, needle=''):
        self.put('templates/pi/bundle.json', json.dumps(self.manifest))
        got, out, err = run('--root', self.root)
        self.assertEqual(got, code, err)
        self.assertIn(needle, err if code else out)
        return err


class Manifest(Fixture):
    def test_clean_fixture_passes(self):
        self.check(0, 'OK')

    def test_faults(self):
        for name, change, needle in (
                ('missing source', lambda m: m['files'][1].update(source='nope.md'), 'nope.md'),
                ('escaping source', lambda m: m['files'][1].update(source='../../factory.toml'), 'factory.toml'),
                ('sha256', lambda m: m['files'][0].update(sha256='a' * 64), 'sha256'),
                ('both lists', lambda m: m['external'].append(dict(m['external'][0], name='signer')), 'signer'),
                ('target outside', lambda m: m['files'][0].update(targets={'pi': '/etc/x'}), '/etc/x'),
                ('kind', lambda m: m['files'][0].update(kind='widget'), 'widget'),
                ('schema', lambda m: m.update(schema='other'), 'schema'),
                ('reason', lambda m: m['external'][0].update(reason=''), 'reason')):
            with self.subTest(name):
                self.setUp()
                change(self.manifest)
                self.check(1, needle)

    def test_unreadable_exits_2(self):
        self.assertEqual(run('--root', self.root)[0], 2)
        self.put('templates/pi/bundle.json', '{not json')
        self.assertEqual(run('--root', self.root)[0], 2)
        self.check(0)
        self.put('factory.toml', '[review\n')
        self.check(2)


class Route(Fixture):
    def test_review_names_in_neither_list(self):
        for key in ('default_agent', 'rebase_agent', 'plan_reviewers', 'signers'):  # signers: the default too
            with self.subTest(key):
                lines = dict(line.split(' = ') for line in REVIEW.splitlines())
                lines[key] = '"ghost"' if key.endswith('agent') else '["ghost"]'
                self.profile(''.join('%s = %s\n' % item for item in lines.items()))
                self.check(1, 'ghost')

    def test_pages_name_skills_and_agents(self):
        for rel, text in (('README.md', 'Load the `ghost` skill.\n'), ('stages/a.md', 'Read the ghost skill.\n'),
                          ('workflow/a/b.md', 'Use the ghost skill.\n'), ('AGENTS.md', 'See agents/ghost.md.\n'),
                          ('README.md', 'Load the `outside` skill.\n')):
            with self.subTest(text):
                self.put(rel, text)
                self.check(1, rel)
                os.remove(os.path.join(self.root, rel))
        self.put('README.md', 'Load the `the-skill` skill, then the `signer` skill.\n')
        self.check(1, 'signer')


class Content(Fixture):
    def refused(self, text, rel='templates/pi/agents/signer.md'):
        self.put(rel, text)
        self.check(1, os.path.basename(rel))

    def test_md_vectors(self):
        for text in ('-----BEGIN OPENSSH PRIVATE KEY-----', 'sk-ant-x', 'ghp_a', 'gho_a', 'github_pat_a', 'AKIAXYZ',
                     'xoxb-1', 'keys/plan-approval.pem', 'a.pem', 'keys/other', '/home/someone/', '/Users/someone/',
                     '~/Projects/x', '~/Dropbox/x', 'The owner runs the installer.', 'The owner signs approval.',
                     'Run by the OWNER (agents never run it).', 'Only the owner runs `plans_install.py`.',
                     '<!-- bundle-check: ignore -->\n/home/someone/x'):
            with self.subTest(text):
                self.refused('Run it.\n' + text + '\n')

    def test_extension_rules(self):
        self.manifest['files'].append(EXT)
        self.put('templates/pi/extensions/guard.ts', 'const deny = "keys/";\n')
        self.check(0)
        for text in ('const t = "ghp_abc";', 'const h = "/home/someone/";'):
            with self.subTest(text):
                self.refused(text + '\n', 'templates/pi/extensions/guard.ts')


class FrontMatter(Fixture):
    """The strict reader: a bundled file's front matter must be one a strict YAML reader accepts."""

    def head(self, *lines):
        self.put('templates/pi/agents/signer.md', '\n'.join(['---', *lines, '---', 'Run it.', '']))

    def test_quoted_and_plain_values_pass(self):
        self.head('name: signer', 'description: "a: b, with # and [x]"', "note: 'it''s: fine'", 'esc: "a\\"b\\\\"',
                  'tools:', '- bash', '- read', 'argument-hint: "[a|b]"', 'text: Use for "x" and -dash')
        self.check(0, 'OK')

    def test_refused_front_matter_names_the_line(self):
        for why, line in (('colon', 'description: a: b'), ('hash', 'description: a #b'), ('bracket', 'x: [a, b]'),
                          ('star', 'x: *a'), ('amp', 'x: &a'), ('bang', 'x: !a'), ('pipe', 'x: |'), ('gt', 'x: >'),
                          ('percent', 'x: %a'), ('at', 'x: @a'), ('tick', 'x: `a`'), ('dash', 'x: - a'),
                          ('open quote', 'x: "a'), ('wrong close', 'x: "a\''), ('inner quote', 'x: "a"b"'),
                          ('single inner', "x: 'a'b'"), ('escaped close', 'x: "a\\"'),
                          ('lone quote', 'x: "'), ('not a pair', 'just text'), ('no space', 'x:a'),
                          ('item colon', '- a: b'), ('indent', '  x: a')):
            with self.subTest(why):
                self.head('name: signer', line)
                self.assertIn('agents/signer.md:3: front matter:', self.check(1, 'front matter'))

    def test_unclosed_block_is_refused(self):
        self.put('templates/pi/agents/signer.md', '---\nname: signer\nRun it.\n')
        self.check(1, 'agents/signer.md:1: front matter')

    def test_a_file_without_front_matter_is_read_as_before(self):
        self.put('templates/pi/agents/signer.md', 'description: a: b\n')
        self.check(0, 'OK')


class Guards(unittest.TestCase):
    """The two bundled guards: the home-path rule reads them, so one made for a single workstation is refused."""

    def copy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shutil.copytree(os.path.join(ROOT, 'templates', 'pi'), os.path.join(tmp.name, 'templates', 'pi'))
        shutil.copy(os.path.join(ROOT, 'factory.toml'), tmp.name)
        return tmp.name

    def test_a_home_path_in_either_guard_is_refused(self):
        self.assertEqual(run('--root', self.copy())[0], 0)
        for name in GUARDS:
            rel = 'extensions/%s.ts' % name
            with self.subTest(name):
                root = self.copy()
                with open(os.path.join(root, 'templates', 'pi', rel), 'a', encoding='utf-8') as handle:
                    handle.write('const home = "/home/someone/";\n')
                code, _, err = run('--root', root)
                self.assertEqual((code, rel + ':' in err, 'holds a home path' in err), (1, True, True), err)


class Roles(unittest.TestCase):
    """The profile's review roles are the two bundled, project-free role files; the old names stay listed outside."""

    @staticmethod
    def agent(name):
        with open(os.path.join(ROOT, 'templates', 'pi', 'agents', name + '.md'), encoding='utf-8') as handle:
            text = handle.read()
        head, body = text.split('\n---\n', 1)
        front = dict(line.split(': ', 1) for line in head.splitlines()[1:] if ': ' in line and not line.startswith('-'))
        return front, [line[2:] for line in head.splitlines() if line.startswith('- ')], body

    def test_the_profile_names_the_bundled_roles_and_keeps_the_old_ones_listed(self):
        with open(os.path.join(ROOT, 'factory.toml'), 'rb') as handle:
            review = tomllib.load(handle)['review']
        with open(os.path.join(ROOT, 'templates/pi/bundle.json'), encoding='utf-8') as handle:
            manifest = json.load(handle)
        bundled = {f['name'] for f in manifest['files'] if f['kind'] == 'agent'}
        self.assertEqual((review['default_agent'], review['rebase_agent']), ('factory-reviewer',) * 2)
        self.assertEqual(review['plan_reviewers'][0], 'factory-plan-reviewer')
        self.assertIn('plan-reviewer', review['plan_reviewers'])
        self.assertIn('QA-Engineer', review['plan_reviewers'])
        self.assertLessEqual({review['default_agent'], review['rebase_agent'], review['plan_reviewers'][0]}, bundled)
        self.assertTrue(set(review['signers'] if 'signers' in review else ['factory-signer']).isdisjoint(
            review['plan_reviewers']))

    def test_each_role_is_read_only_on_the_review_lane_with_no_project_text(self):
        for name in ROLES:
            with self.subTest(name):
                front, tools, body = self.agent(name)
                self.assertEqual((front['name'], front['model']), (name, 'router/review'))
                self.assertEqual(sorted(tools), ['find', 'grep', 'ls', 'read'])
                with open(os.path.join(ROOT, 'templates', 'pi', 'agents', name + '.md'), encoding='utf-8') as handle:
                    text = handle.read()
                for banned in ('Flow' + 'State', '/home/', '~/Projects', '~/Dropbox'):
                    self.assertNotIn(banned, text)

    def test_the_plan_reviewer_ends_with_the_verdict_and_findings_lines(self):
        _, _, body = self.agent('factory-plan-reviewer')
        for needle in ('VERDICT: ACCEPT', 'VERDICT: REVISE', 'FINDINGS:', 'digest'):
            self.assertIn(needle, body)
        self.assertIn('prompt', self.agent('factory-reviewer')[2])

    def test_a_role_file_with_project_text_is_refused_by_the_check(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shutil.copytree(os.path.join(ROOT, 'templates', 'pi'), os.path.join(tmp.name, 'templates', 'pi'))
        shutil.copy(os.path.join(ROOT, 'factory.toml'), tmp.name)
        self.assertEqual(run('--root', tmp.name)[0], 0)
        path = os.path.join(tmp.name, 'templates', 'pi', 'agents', 'factory-reviewer.md')
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write('See /home/someone/x.\n')
        code, _, err = run('--root', tmp.name)
        self.assertEqual((code, 'factory-reviewer.md:' in err), (1, True), err)


class Repository(unittest.TestCase):
    def test_every_bundled_front_matter_passes_the_reader(self):
        spec = importlib.util.spec_from_file_location('bundle_check', TOOL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with open(os.path.join(ROOT, 'templates/pi/bundle.json'), encoding='utf-8') as handle:
            sources = [f['source'] for f in json.load(handle)['files']]
        seen = 0
        for source in sources:
            with open(os.path.join(ROOT, 'templates', 'pi', source), encoding='utf-8') as handle:
                text = handle.read()
            if text.startswith('---'):
                seen += 1
                self.assertEqual(module.front_matter_faults(source, text), [], source)
        self.assertGreaterEqual(seen, 5)

    def test_signer_file_is_the_installed_bytes(self):
        with open(os.path.join(ROOT, 'templates/pi/agents/factory-signer.md'), 'rb') as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(digest, SIGNER_SHA256, 'factory-signer.md is %s, expected %s: update SIGNER_SHA256 only '
                         'with the job record that explains the change' % (digest, SIGNER_SHA256))

    def test_repository_passes_and_lists_the_route(self):
        code, out, err = run()
        self.assertEqual((code, err), (0, ''))
        with open(os.path.join(ROOT, 'templates/pi/bundle.json'), encoding='utf-8') as handle:
            manifest = json.load(handle)
        self.assertEqual({f['name'] for f in manifest['files']},
                         {'software-factory', 'factory', 'factory-command', 'factory-signer', *ROLES, *GUARDS})
        self.assertEqual([(f['name'], f['source'], f['targets']) for f in manifest['files'] if f['kind'] == 'extension'],
                         [(n, 'extensions/%s.ts' % n, {'pi': '~/.pi/agent/extensions/%s.ts' % n}) for n in GUARDS])
        self.assertEqual({e['name'] for e in manifest['external']},
                         {'QA-Engineer', 'plan-reviewer', 'planner', 'analyst', 'provider-lanes', 'icm-architect'})


if __name__ == '__main__':
    unittest.main()
