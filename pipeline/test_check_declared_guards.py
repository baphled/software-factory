"""declared_guards.py: the guards a packet's approved plan declares, from the `Guards:` lines of its Test oracle."""
import hashlib, json, os, subprocess, sys, tempfile, unittest  # on one line, as test_red_on_base.py writes its own

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, 'checks', 'declared_guards.py')
TEMPLATE = os.path.join(os.path.dirname(HERE), 'templates', 'evidence', 'PLAN-TEMPLATE.md')
USAGE, DROP = 'usage: declared_guards.py PACKET_FILE PLANS_DIR\n', object()  # DROP: a record key left out
ONE, TWO, THREE = 'specs/test_a.py::ATest.testOne', 'my dir/test_a.py::ATest.test_two', 'a/test_a.py::B.\uff54est_3'
OTHER, BAD = 'specs/test_b.py::ATest.test_other', 'specs/test_a.py ATest.test_x'  # BAD: a span of another form
PLAN = """### AB1 —in prose (not ### AB1 — in prose either), no heading
### AB10 — feature-third-packet: the third
- **Test oracle:**no space is no field
  Guards: `specs/test_none.py::NTest.test_none`
### AB1 — feature-first-packet: the first
- **Inputs:** files, read before - **Test oracle:**
  ~~~
- **Test oracle:** an example in a fence
  Guards: `specs/test_f.py::FTest.test_f`
## in a fence
  ~~~~
  Guards: `specs/test_in.py::ATest.test_input`
- **Test oracle:** the cases; ## in prose is no section.
  Guards: `%s`, `%s`, then words
- a plain bullet, though - **bold**\x0c  Guards: `specs/test_e.py::ATest.test_e`
#### a sub-heading, no end
  Guard: `specs/test_g.py::ATest.test_g`
  Guards, and Guards: `specs/test_g.py::ATest.test_g`
- **Example**: a sub-bullet, no field
  Guards: `%s`
- **Required checks:** checks
  Guards: `specs/test_req.py::ATest.test_req`
### AB2 — feature-second-packet: the second
- **Test oracle:** the cases.
  Guards: `%s`
## 10. Verification and quality gates  ### AB2 — in prose is no heading
  Guards: `specs/test_late.py::LTest.test_late`
""" % (ONE, TWO, THREE, OTHER)  # the \x0c is a form feed: no line end to the plan validator
PLAN_SHA, SAMPLE = hashlib.sha256(PLAN.encode('utf-8')).hexdigest(), 'path/to/test_file.py::ATest.test_case'


class DeclaredGuards(unittest.TestCase):
    """The reader run as a process with `python3 -I` on a record and a plans folder in a temporary folder."""

    def setUp(self):
        self.folder = self.plans = (folder := tempfile.TemporaryDirectory()).name; self.addCleanup(folder.cleanup)

    def run3(self, *args):
        done = subprocess.run([sys.executable, '-I', CHECK, *args], capture_output=True, text=True, timeout=30)
        return done.returncode, done.stdout, done.stderr

    def write(self, path, data):
        with open(path, 'wb') as handle:
            handle.write(data.encode('utf-8') if isinstance(data, str) else data)
        return path

    def read(self, text=PLAN, packet='AB1', name='PLAN-SF-1-r1-sample.md', raw=None, **record):
        """Install TEXT as NAME, write a record for PACKET over it (RECORD overrides keys; DROP leaves one out), run."""
        data = raw if raw is not None else text.encode('utf-8'); self.write(os.path.join(self.plans, name), data)
        keys = {'packet_id': 'PLAN-SF-1/' + packet, 'plan_ref': 'store/Plans/' + name,
                'plan_sha256': hashlib.sha256(data).hexdigest(), **record}
        return self.run3(self.write(os.path.join(self.folder, 'packet.json'),
                                    json.dumps({k: v for k, v in keys.items() if v is not DROP})), self.plans)

    def refused(self, result, why=''):
        code, out, err = result
        self.assertEqual((code, out), (1, ''), err)
        self.assertTrue(err.startswith('declared-guards: refused: ' + why) and err.count('\n') == 1, err)

    def test_it_prints_the_guards_of_its_own_packet_s_test_oracle_in_order(self):
        self.assertEqual(self.read(), (0, '%s\n%s\n%s\n' % (ONE, TWO, THREE), ''))
        self.assertEqual(self.read(packet='AB2'), (0, OTHER + '\n', ''))

    def test_a_record_that_names_no_plan_or_a_packet_with_no_oracle_declares_no_guards(self):
        self.assertEqual(self.read(plan_ref=DROP, plan_sha256=DROP), (0, '', ''))
        self.assertEqual(self.read(packet='AB10'), (0, '', ''))

    def test_each_fault_is_refused_with_one_line_and_no_guard(self):
        os.mkdir(os.path.join(self.plans, 'folder.md')); os.mkfifo(os.path.join(self.plans, 'pipe.md'))
        for name, why in (('none.md', ''), ('folder.md', ' is not a regular file'),  # as the record, as the plan
                          ('pipe.md', ' is not a regular file')):
            with self.subTest(name=name):
                self.refused(self.run3(os.path.join(self.plans, name), self.plans), 'packet record' + why)
                self.refused(self.read(plan_ref='x/' + name, plan_sha256='0' * 64), 'plan' + why)
        for data in (b'{', b'[]', b'[' * 100000, b'{"packet_id": "P", "x\xff": 1}'):  # no JSON, a list, deep, not UTF-8
            with self.subTest(record=data[:6]):
                self.refused(self.run3(self.write(os.path.join(self.plans, 'r'), data), self.plans), 'packet record')
        self.refused(self.run3('/proc/self/mem', self.plans), 'packet record cannot be')  # opened, then not read
        for keys in ({'plan_ref': None}, {'plan_ref': 5}, {'packet_id': 5}, {'packet_id': DROP},
                     {'plan_sha256': DROP}, {'plan_sha256': 'abc'}, {'name': '.h.md'}, {'plan_ref': 'x/..'},
                     {'plan_ref': 'a\x00b'}, {'packet_id': 'PLAN-SF-1/ZZ9'}):
            with self.subTest(keys=keys): self.refused(self.read(**keys))
        self.refused(self.read(plan_ref='x/'), 'packet record plan_ref')  # no string or ending in nothing: named
        self.refused(self.read(packet_id='PLAN-SF-1/'), 'packet record packet_id')
        self.refused(self.read(packet_id='PLAN-SF-1/AB\n2'), "plan has no packet 'AB\\n2'")  # the id shown as data
        for span in ('none', '`a A.test_x`', *('`a.py::A.r`|`a.py::A.tes`|`a.py::A.test-`|`a::A.test`|`a.py::A-.test`'
                     '|`a.py.txt::A.test`|`a.px::A.test`|`apy::A.test`|`a.py::A.test```|`a:b.py::A.test`'
                     '|` a.py::A.test`|`:a.py::A.test`|`#a.py::A.test`|`\ufeff#x.py::A.test`'.split('|'))):
            with self.subTest(span=span):
                self.refused(self.read(PLAN.replace('`%s`' % OTHER, span), packet='AB2'), 'guards')
        self.refused(self.read(PLAN.replace('  Guard: ', '  Guards: `%s`, `%s` ' % (ONE, BAD))), 'guards')  # no output
        self.refused(self.read(raw=PLAN.encode() + b'\xff'), 'plan')  # not UTF-8, its digest right
        self.refused(self.read(text=PLAN + 'x', plan_sha256=PLAN_SHA), 'plan')  # changed after the record
        self.refused(self.read(text=PLAN + '```\n'), 'plan has a code fence never closed')
        self.refused(self.read(text=PLAN + '~~~\n```\n'), 'plan has a code fence never closed')

    def test_usage_is_two_arguments_none_starting_with_a_dash(self):
        for args in ((), ('a', 'b', 'c'), ('-a', 'b'), ('a', '-b'), ('--help',)):
            with self.subTest(args=args): self.assertEqual(self.run3(*args), (2, '', USAGE))

    def test_the_plan_template_s_sample_packet_declares_its_sample_guard(self):
        with open(TEMPLATE, encoding='utf-8') as handle: text = handle.read()
        self.assertEqual((text.count('Guards:'), self.read(text)), (1, (0, SAMPLE + '\n', '')))

