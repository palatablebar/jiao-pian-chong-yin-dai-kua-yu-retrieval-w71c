from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import uuid


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def instant(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('expected ISO-8601 timestamp')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('timestamp must include a time zone')
    return result.astimezone(timezone.utc).isoformat(timespec='microseconds')


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


class Conflict(ValueError):
    pass


class Missing(LookupError):
    pass


SCHEMA = '''
CREATE TABLE IF NOT EXISTS revisions (
    channel TEXT NOT NULL, revision TEXT NOT NULL, parent TEXT,
    records TEXT NOT NULL, rejected TEXT NOT NULL, content_hash TEXT NOT NULL,
    PRIMARY KEY(channel, revision)
);
CREATE TABLE IF NOT EXISTS publications (
    sequence INTEGER PRIMARY KEY, channel TEXT NOT NULL,
    revision TEXT NOT NULL, effective TEXT NOT NULL, action TEXT NOT NULL,
    FOREIGN KEY(channel,revision) REFERENCES revisions(channel,revision)
);
CREATE INDEX IF NOT EXISTS publication_lookup
    ON publications(channel, effective DESC, sequence DESC);
CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY, observed TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bags (
    bag TEXT PRIMARY KEY, rolls TEXT NOT NULL, settings TEXT NOT NULL DEFAULT '{}',
    opening TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bag_submissions (
    sequence INTEGER PRIMARY KEY, bag TEXT NOT NULL, observed TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS work_orders (
    bag TEXT NOT NULL, roll TEXT NOT NULL, payload TEXT NOT NULL, issued TEXT NOT NULL,
    PRIMARY KEY(bag, roll)
);
CREATE TABLE IF NOT EXISTS pending_notes (
    bag TEXT NOT NULL, roll TEXT NOT NULL, note_id TEXT NOT NULL, signature TEXT NOT NULL,
    payload TEXT NOT NULL, observed TEXT NOT NULL, closed TEXT, outcome TEXT,
    PRIMARY KEY(bag, roll, note_id)
);
'''


class Registry:
    def __init__(self, path, stages):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stages = dict(stages)
        with closing(self.connect()) as connection:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(SCHEMA)

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @contextmanager
    def write(self):
        with closing(self.connect()) as connection:
            connection.execute('BEGIN IMMEDIATE')
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    def module(self, channel):
        try:
            return self.stages[channel]
        except KeyError:
            raise Missing('unknown business channel') from None

    def current(self, connection, channel, at=None):
        sql = '''SELECT revision,effective,sequence,action FROM publications WHERE channel=?'''
        params = (channel,)
        if at is not None:
            sql += ' AND effective<=?'
            params += (at,)
        return connection.execute(sql+' ORDER BY effective DESC,sequence DESC LIMIT 1', params).fetchone()

    def revision(self, connection, channel, version):
        row = connection.execute(
            'SELECT * FROM revisions WHERE channel=? AND revision=?', (channel, version),
        ).fetchone()
        if row is None:
            raise Missing(f'revision {version!r} is unavailable in {channel}')
        return row

    def activate(self, connection, channel, version, at, expected, action):
        previous = self.current(connection, channel)
        head = previous['revision'] if previous else None
        if expected != head:
            raise Conflict(f'head changed in {channel}: {head!r}')
        if previous and at < previous['effective']:
            raise Conflict('publication cannot precede the existing head')
        event = connection.execute(
            'INSERT INTO publications(channel,revision,effective,action) VALUES(?,?,?,?)',
            (channel, version, at, action),
        )
        return {'channel': channel, 'revision': version, 'effective': at, 'sequence': event.lastrowid, 'action': action}

    def publish(self, channel, command):
        with self.write() as connection:
            return self._publish(connection, channel, command)

    def _publish(self, connection, channel, command):
        stage = self.module(channel)
        version = command.get('revision')
        if not isinstance(version, str) or not 1 <= len(version) <= 80 or not version.strip():
            raise ValueError('revision must be a nonempty string up to 80 characters')
        at = instant(command['effective'])
        expected = command.get('expected')
        rows = command['rows']
        if not isinstance(rows, list) or len(rows) > 5000:
            raise ValueError('rows must be a list with at most 5000 entries')
        mode, baseline, accepted, rejected = self.materialize(connection, channel, command, stage, expected, rows)
        if rejected and command.get('accept_partial', False) is not True:
            raise ValueError(f'{len(rejected)} rejected rows in {channel}; inspect before allowing partial publication')
        fingerprint = digest([expected, mode, accepted, rejected])
        existing = connection.execute(
            'SELECT content_hash FROM revisions WHERE channel=? AND revision=?', (channel, version),
        ).fetchone()
        if existing:
            if existing['content_hash'] != fingerprint:
                raise Conflict('revision names identify immutable content')
            prior_event = self.current(connection, channel)
            if prior_event and prior_event['revision'] == version and prior_event['effective'] == at:
                return dict(prior_event, channel=channel, rejected=rejected, records=len(accepted))
            raise Conflict('use rollback to reactivate an existing revision')
        connection.execute(
            'INSERT INTO revisions VALUES(?,?,?,?,?,?)',
            (channel, version, expected, canonical(accepted), canonical(rejected), fingerprint),
        )
        return dict(self.activate(connection, channel, version, at, expected, 'publish'),
                    records=len(accepted), rejected=rejected)

    def materialize(self, connection, channel, command, stage, expected, rows):
        mode = command.get('mode', 'replace')
        if mode not in {'replace', 'delta'}:
            raise ValueError('mode must be replace or delta')
        parent = self.revision(connection, channel, expected) if expected else None
        baseline = json.loads(parent['records']) if parent and mode == 'delta' else []
        accepted, rejected = stage.materialize(baseline, rows, allow_remove=mode == 'delta')
        return mode, baseline, accepted, rejected

    def review(self, channel, command):
        stage = self.module(channel)
        expected = command.get('expected')
        effective = instant(command['effective'])
        rows = command['rows']
        if not isinstance(rows, list) or len(rows) > 5000:
            raise ValueError('rows must be a list with at most 5000 entries')
        with closing(self.connect()) as connection:
            connection.execute('BEGIN')
            head = self.current(connection, channel)
            if expected != (head['revision'] if head else None):
                raise Conflict('revision review must use the current head')
            if head and effective < head['effective']:
                raise Conflict('proposed time precedes the active head')
            mode, _, accepted, rejected = self.materialize(connection, channel, command, stage, expected, rows)
            previous = json.loads(self.revision(connection, channel, expected)['records']) if head else []
        return {'channel': channel, 'effective': effective, 'expected': expected, 'mode': mode,
                'impact': stage.review(previous, accepted), 'rejected': rejected,
                'publishable': not rejected or command.get('accept_partial', False) is True}

    def rollback(self, channel, command):
        self.module(channel)
        with self.write() as connection:
            version = command['revision']
            self.revision(connection, channel, version)
            if command.get('expected') == version:
                raise Conflict('rollback target is already the head')
            return self.activate(connection, channel, version, instant(command['effective']),
                                 command.get('expected'), 'rollback')

    def provision(self, fixture):
        with self.write() as connection:
            for channel, rows in fixture['channels'].items():
                if self.current(connection, channel) is None:
                    self._publish(connection, channel, {
                        'revision': 'baseline', 'effective': fixture['effective'], 'rows': rows,
                        'accept_partial': True,
                    })

    def history(self, channel):
        self.module(channel)
        with closing(self.connect()) as connection:
            entries = connection.execute('''
                SELECT p.sequence,p.revision,p.effective,p.action,r.parent,r.content_hash,r.rejected
                FROM publications p JOIN revisions r USING(channel,revision)
                WHERE p.channel=? ORDER BY p.sequence DESC LIMIT 100
            ''', (channel,)).fetchall()
            return [dict(row, rejected=json.loads(row['rejected'])) for row in entries]

    def browse(self, channel, options):
        source = self.module(channel)
        at = instant(options.get('at', utc_now()))
        with closing(self.connect()) as connection:
            connection.execute('BEGIN')
            active = self.current(connection, channel, at)
            if active is None:
                raise Missing('no effective publication')
            record = self.revision(connection, channel, active['revision'])
            rows = json.loads(record['records'])
        return dict(source.browse(rows, options, at), channel=channel, version=active['revision'],
                    sequence=active['sequence'])

    def decide(self, request, *, retain=True):
        from . import bag

        if not isinstance(request, dict):
            raise ValueError('request must be a JSON object')
        at = instant(request.get('at', utc_now()))
        if bag.is_bag_request(request):
            return self.decide_bag(request, at=at, retain=retain)
        with closing(self.connect()) as connection:
            connection.execute('BEGIN')
            decided = self._route(connection, request, at)
        if isinstance(decided, dict) and decided.get('status') == 'unavailable':
            return decided
        decision = {'status': 'served', 'at': at, 'trace': decided['trace'], 'result': decided['result']}
        if retain:
            decision['receipt'] = uuid.uuid4().hex
            with self.write() as connection:
                connection.execute('INSERT INTO decisions VALUES(?,?,?)',
                                   (decision['receipt'], utc_now(), canonical(decision)))
        return decision

    def _route(self, connection, request, at):
        context = {}
        dependencies = {}
        trace = []
        for channel, stage in self.stages.items():
            active = self.current(connection, channel, at)
            if active is None:
                return {'status': 'unavailable', 'reason': 'no_effective_revision', 'channel': channel, 'at': at}
            revision = self.revision(connection, channel, active['revision'])
            rows = json.loads(revision['records'])
            consumed = {name: dependencies[name] for name in stage.UPSTREAM}
            result = stage.run(rows, request, context, at)
            dependency = digest([channel, active['sequence'], revision['content_hash'], consumed, result])
            dependencies[channel] = dependency
            trace.append({'channel': channel, 'revision': active['revision'], 'activation': active['sequence'],
                          'depends_on': consumed, 'fingerprint': dependency,
                          'quarantined': len(json.loads(revision['rejected']))})
            context[channel] = result
        return {'trace': trace, 'result': result, 'context': context}

    def _roll_evaluation(self, connection, request, at):
        routed = self._route(connection, request, at)
        if routed.get('status') == 'unavailable':
            return routed
        return {'context': routed['context'], 'decision': {'trace': routed['trace'], 'result': routed['result']}}

    def decide_bag(self, request, *, at=None, retain=True):
        from . import bag

        if not isinstance(request, dict):
            raise ValueError('request must be a JSON object')
        at = at or instant(request.get('at', utc_now()))
        number = bag.bag_number(request)
        release = bag.release_policy(request)
        supplied = bag.provided_rolls(request)

        with closing(self.connect()) as probe:
            probe.execute('BEGIN')
            for channel, stage in self.stages.items():
                if self.current(probe, channel, at) is None:
                    return {'status': 'unavailable', 'reason': 'no_effective_revision',
                            'channel': channel, 'at': at}

        with self.write() as connection:
            head = connection.execute('SELECT * FROM bags WHERE bag=?', (number,)).fetchone()
            stored = json.loads(head['rolls']) if head else []
            stored_settings = json.loads(head['settings']) if head else {}
            settings = bag.bag_settings(request, stored_settings)
            rolls = bag.merge_rolls(supplied, stored) if stored else supplied
            if not rolls:
                raise ValueError('a bag must carry at least one roll')
            connection.execute(
                '''INSERT INTO bags(bag,rolls,settings,opening,updated) VALUES(?,?,?,?,?)
                   ON CONFLICT(bag) DO UPDATE SET rolls=excluded.rolls, settings=excluded.settings,
                   updated=excluded.updated''',
                (number, canonical(rolls), canonical(settings), head['opening'] if head else at, at),
            )
            request = {**request, **settings}
            stored_orders = {
                row['roll']: json.loads(row['payload'])
                for row in connection.execute('SELECT roll,payload FROM work_orders WHERE bag=?', (number,))
            }
            supplied_markings = {item['roll']: item['marking'] for item in supplied if item['marking'] is not None}
            for roll, order in stored_orders.items():
                changed = supplied_markings.get(roll)
                if changed is not None and changed != order.get('marking'):
                    raise Conflict(f'roll {roll!r} already has a work order for a different marking; '
                                   'issue a new bag instead of rewriting the label')
            stored_notes = {
                row['roll']: json.loads(row['payload'])
                for row in connection.execute(
                    'SELECT roll,payload FROM pending_notes WHERE bag=? AND closed IS NULL', (number,)
                )
            }
            closed_notes = [dict(json.loads(row['payload']), closed=row['closed'], outcome=row['outcome'])
                            for row in connection.execute(
                                'SELECT payload,closed,outcome FROM pending_notes WHERE bag=? '
                                'AND closed IS NOT NULL ORDER BY closed,note_id', (number,)
                            )]

            evaluations = {}
            for row in rolls:
                if not row.get('marking'):
                    evaluations[row['roll']] = {'context': {}, 'decision': {'trace': []}}
                    continue
                rolled = bag.roll_request(request, row['marking'], at)
                evaluations[row['roll']] = self._roll_evaluation(connection, rolled, at)

            result, new_orders, note_writes, note_reopens, note_closures = bag.assemble(
                bag=number, release=release, rolls=rolls, evaluations=evaluations,
                existing_orders=stored_orders, open_notes=stored_notes,
                closed_notes=closed_notes, at=at,
            )
            trace = self._bag_trace(connection, at)
            for roll, order in new_orders.items():
                connection.execute(
                    'INSERT OR REPLACE INTO work_orders(bag,roll,payload,issued) VALUES(?,?,?,?)',
                    (number, roll, canonical(order), at),
                )
            for note in note_writes:
                connection.execute(
                    '''INSERT OR REPLACE INTO pending_notes
                       (bag,roll,note_id,signature,payload,observed,closed,outcome)
                       VALUES(?,?,?,?,?,?,NULL,NULL)''',
                    (number, note['roll'], note['id'], note['signature'], canonical(note), at),
                )
            for note in note_reopens:
                connection.execute(
                    'UPDATE pending_notes SET closed=NULL, outcome=NULL, observed=? '
                    'WHERE bag=? AND roll=? AND note_id=?',
                    (at, number, note['roll'], note['id']),
                )
            for roll, note_id, outcome in note_closures:
                connection.execute(
                    'UPDATE pending_notes SET closed=?, outcome=? WHERE bag=? AND roll=? AND note_id=? '
                    'AND closed IS NULL',
                    (at, outcome, number, roll, note_id),
                )

        decision = {'status': 'served', 'at': at, 'bag': number, 'trace': trace, 'result': result}
        if retain:
            decision['receipt'] = uuid.uuid4().hex
            with self.write() as connection:
                connection.execute('INSERT INTO decisions VALUES(?,?,?)',
                                   (decision['receipt'], utc_now(), canonical(decision)))
                connection.execute(
                    'INSERT INTO bag_submissions(bag,observed,payload) VALUES(?,?,?)',
                    (number, utc_now(), canonical({'receipt': decision['receipt'], 'state': result['state'],
                                                   'release': release,
                                                   'rolls': [entry['roll'] for entry in result['rolls']]})),
                )
        return decision

    def _bag_trace(self, connection, at):
        trace = []
        for channel in self.stages:
            active = self.current(connection, channel, at)
            if active is None:
                return []
            revision = self.revision(connection, channel, active['revision'])
            trace.append({'channel': channel, 'revision': active['revision'], 'activation': active['sequence'],
                          'quarantined': len(json.loads(revision['rejected']))})
        return trace

    def bag_state(self, number):
        with closing(self.connect()) as connection:
            head = connection.execute('SELECT * FROM bags WHERE bag=?', (number,)).fetchone()
            if head is None:
                raise Missing('bag is unavailable')
            orders = [json.loads(row['payload']) for row in connection.execute(
                'SELECT payload FROM work_orders WHERE bag=? ORDER BY roll', (number,))]
            notes = [json.loads(row['payload']) for row in connection.execute(
                'SELECT payload FROM pending_notes WHERE bag=? AND closed IS NULL ORDER BY roll,note_id', (number,))]
            closed = [dict(json.loads(row['payload']), closed=row['closed'], outcome=row['outcome'])
                      for row in connection.execute(
                          'SELECT payload,closed,outcome FROM pending_notes WHERE bag=? AND closed IS NOT NULL '
                          'ORDER BY closed,note_id', (number,))]
            submissions = [dict(json.loads(row['payload']), observed=row['observed'])
                           for row in connection.execute(
                               'SELECT observed,payload FROM bag_submissions WHERE bag=? ORDER BY sequence', (number,))]
        return {'bag': number, 'rolls': json.loads(head['rolls']), 'settings': json.loads(head['settings']),
                'opened': head['opening'], 'updated': head['updated'], 'work_orders': orders,
                'pending': notes, 'resolved': closed, 'submissions': submissions}

    def receipt(self, identifier):
        with closing(self.connect()) as connection:
            row = connection.execute('SELECT payload FROM decisions WHERE id=?', (identifier,)).fetchone()
            if row is None:
                raise Missing('receipt is unavailable')
            return json.loads(row['payload'])
