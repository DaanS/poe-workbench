"""Client for the persistent PoB damage oracle (tools/pob_oracle.lua via pob_headless.sh --oracle).

PoB stays the single source of truth for damage and speed. Answers are cached in memory and on disk,
keyed by the build file's content hash, the base args and the query, so a rerun of a simulation is instant.
"""
import hashlib, json, os, subprocess, tempfile
from . import jsonfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class MissingSkill(RuntimeError):
    """A query named a skill the build doesn't have (e.g. the player removed the gem). .skill = its name."""
    def __init__(self, skill, build):
        self.skill = skill
        super().__init__('%s has no skill %r' % (os.path.relpath(build, ROOT), skill))


class Oracle:
    def __init__(self, build, base_args=(), persist=True, record=None):
        """persist=False: keep the cache in memory only (parallel workers). record: a list that every query
        (skill, statSet, config) is appended to, cached or not."""
        self.persist = persist
        self.record = record
        self.build = os.path.abspath(build)
        self.base_args = list(base_args)
        h = hashlib.sha256(open(self.build, 'rb').read())
        h.update(open(os.path.join(ROOT, 'tools', 'pob_oracle.lua'), 'rb').read())  # new output fields -> new cache
        # this checkout's vendor/pob in step with patches/pob (once per process tree), before reading its version
        if not os.environ.get('POB_SYNCED'):
            subprocess.run(['bash', os.path.join(ROOT, 'tools', 'pob_sync.sh')], check=True)
            os.environ['POB_SYNCED'] = '1'
        # PoB's content (vendor/pob tree, plus uncommitted changes), not its commit: checkouts that built the same
        # patches share answers; a PoB patch or rebuild -> new cache
        pob = os.path.join(ROOT, 'vendor', 'pob')
        h.update(subprocess.run(['git', '-C', pob, 'rev-parse', 'HEAD^{tree}'], capture_output=True).stdout)
        h.update(subprocess.run(['git', '-C', pob, 'diff', 'HEAD'], capture_output=True).stdout)
        for a in self.base_args:
            h.update(a.encode())
            if a.startswith('@'):
                h.update(open(os.path.join(ROOT, a[1:]), 'rb').read())
        self.key = h.hexdigest()[:16]
        os.makedirs(os.path.join(ROOT, 'builds', 'cache'), exist_ok=True)
        self.cache_path = os.path.join(ROOT, 'builds', 'cache', 'oracle-%s.json' % self.key)
        self.cache = jsonfile.load(self.cache_path) if persist else {}
        self.proc = None
        self.next_id = 1
        self.dirty = False
        self.tree = None          # None = the build's own tree, else a sorted tuple of node ids
        self.attribute = None
        self.proc_tree = (None, None)   # (tree, attribute) the PoB process currently has

    def set_tree(self, nodes=None, attribute=None):
        """Use this set of allocated node ids (incl. class start / ascendancy) for following queries; None = build's.
        attribute: what newly allocated "+5 to any Attribute" nodes give (PoB's oracle default: Dexterity)."""
        self.tree = tuple(sorted(int(n) for n in nodes)) if nodes is not None else None
        self.attribute = attribute if nodes is not None else None   # the build's own tree has its own choices

    def _tree_key(self):
        if self.tree is None:
            return None
        attr = self.attribute
        return hashlib.sha256((repr(self.tree) + ('' if attr in (None, 'Dexterity') else attr)).encode()).hexdigest()[:16]

    def _sync_tree(self):
        if not self.proc:
            self._start()
        if self.proc_tree != (self.tree, self.attribute):
            q = {'op': 'tree', 'nodes': list(self.tree)} if self.tree is not None else {'op': 'tree'}
            if self.tree is not None and self.attribute:
                q['attribute'] = self.attribute
            self.last_tree_swap = self._ask(q)
            self.proc_tree = (self.tree, self.attribute)

    def _start(self):
        cmd = ['bash', 'tools/pob_headless.sh', '--oracle', self.build] + self.base_args
        self.stderr = tempfile.TemporaryFile()   # PoB's error output, shown if it dies
        self.proc = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self.stderr, text=True, bufsize=1)
        self._read()  # {"ready": true}

    def _read(self):
        for line in self.proc.stdout:
            if line.startswith('@@ORACLE '):
                return json.loads(line[9:])
        self.stderr.seek(0)
        tail = self.stderr.read().decode(errors='replace').strip().splitlines()[-15:]
        raise RuntimeError('oracle exited (%s)%s' % (self.build, ''.join('\n  ' + l for l in tail)))

    def query(self, skill, stat_set=None, **config):
        q = {'skill': skill, 'statSet': stat_set, 'config': dict(sorted(config.items()))}
        if self.record is not None:
            self.record.append(q)
        k = json.dumps(dict(q, tree=self._tree_key()) if self.tree is not None else q, sort_keys=True)
        if k not in self.cache:
            self._sync_tree()
            self.cache[k] = self._ask(dict(q, op='query'))
            self.dirty = True
        return Result(self.cache[k])

    def _ask(self, q):
        if not self.proc:
            self._start()
        q = dict(q, id=self.next_id)
        self.next_id += 1
        self.proc.stdin.write(json.dumps(q) + '\n')
        self.proc.stdin.flush()
        res = self._read()
        if 'error' in res:
            if str(res['error']).startswith('skill not found: '):
                raise MissingSkill(res['error'][len('skill not found: '):], self.build)
            raise RuntimeError('oracle: %s (%s)' % (res['error'], q))
        return res

    def info(self):
        """Skills (with supports' constant stats) and every allocated tree / equipped item text line."""
        k = '__info__' + ('' if self.tree is None else self._tree_key())
        if k not in self.cache:
            self._sync_tree()
            self.cache[k] = self._ask({'op': 'info'})
            self.dirty = True
        return self.cache[k]

    def has_skill(self, name):
        """Whether the build has this active skill (by name)."""
        return any(sk['name'] == name for sk in self.info()['skills'])

    def close(self):
        if self.dirty and self.persist:
            jsonfile.save(self.cache_path, self.cache)
            self.dirty = False
        if self.proc:
            try:
                self.proc.stdin.write('{"op":"quit"}\n')
                self.proc.stdin.flush()
                self.proc.wait(timeout=10)
            except Exception:
                self.proc.kill()
            self.proc = None


class Result(dict):
    @property
    def per_use(self):
        """Damage of one use of the skill (both hands if it hits with both), from PoB's TotalDPS / Speed."""
        s = self.get('Speed') or 0
        return (self.get('TotalDPS') or 0) / s if s else (self.get('AverageDamage') or 0)

    @property
    def use_time(self):
        """Seconds per use, ignoring any cooldown cap (PoB's CastRate per hand, averaged)."""
        rates = [h.get('CastRate') for h in (self.get('mainHand'), self.get('offHand')) if h and h.get('CastRate')]
        rate = sum(rates) / len(rates) if rates else (self.get('CastRate') or self.get('Speed'))
        return 1.0 / rate
