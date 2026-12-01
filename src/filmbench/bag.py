"""One intake bag may hold several rolls, each written on its own.

The bag layer sits above the six routing stages.  A roll is routed with its own
marking only; no sibling roll is ever merged into that request.  Work orders and
pending notes are keyed by ``(bag, roll)`` so re-running the same bag number is
idempotent: a roll that already has a work order never gets a second one.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

RELEASES = {'roll': 'roll', 'partial': 'roll', 'bag': 'bag', 'whole': 'bag', 'all': 'bag'}

BAG_KEYS = ('bag', 'bag_number', 'bag_id', 'bag_no')
RELEASE_KEYS = ('release', 'dispatch', 'policy', 'pickup_policy', 'fulfilment', 'fulfillment')
ROLL_LIST_KEYS = ('rolls', 'roll_labels', 'labels', 'markings')
ROLL_ID_KEYS = ('roll', 'roll_id', 'name', 'label_id', 'id')
ROLL_MARKING_KEYS = ('marking', 'label', 'notation', 'text', 'marking_text')
STAGES = (
    'bag_notation',
    'lab_aliases',
    'process_graph',
    'chemistry_options',
    'scan_constraints',
    'lab_ticket',
)


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def is_bag_request(request):
    """A request is a bag request when it names a bag or lists several rolls."""
    return any(key in request for key in (*BAG_KEYS, *ROLL_LIST_KEYS, 'supplements'))


def bag_number(request):
    for key in BAG_KEYS:
        value = request.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if isinstance(value, str) and value.strip():
            value = value.strip()
            if len(value) > 96 or any(ord(character) < 32 for character in value):
                raise ValueError('bag number must be printable text up to 96 characters')
            return value
    raise ValueError('bag number is required when a bag carries several rolls')


def bag_settings(request, stored):
    """Carry the bag-wide routing fields across a rerun that omits them."""
    settings = {key: stored[key] for key in ('lab', 'dpi', 'frames') if stored.get(key) is not None}
    for key in ('lab', 'dpi', 'frames'):
        if request.get(key) is not None:
            settings[key] = request[key]
    return settings


def release_policy(request):
    for key in RELEASE_KEYS:
        if key in request:
            value = request[key]
            if not isinstance(value, str) or value.strip().lower() not in RELEASES:
                raise ValueError(f'{key} must be one of {sorted(set(RELEASES.values()))}')
            return RELEASES[value.strip().lower()]
    # Default: release each roll as soon as it can be issued.  Holding back a
    # cleared roll only makes sense when the caller asks for a whole-bag
    # promise, so the default keeps work moving.
    return 'roll'


def _text(value, field, limit=96):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be nonempty text')
    value = value.strip()
    if len(value) > limit or any(ord(character) < 32 for character in value):
        raise ValueError(f'{field} must be printable text up to {limit} characters')
    return value


def _marking(value):
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _item(item, position):
    if isinstance(item, str):
        return {'roll': str(position), 'position': position, 'marking': _marking(item)}
    if not isinstance(item, Mapping):
        raise ValueError('each roll must be a marking string or a roll object')
    roll = next((item[key] for key in ROLL_ID_KEYS if key in item), str(position))
    roll = _text(roll, 'roll identifier')
    marking = next((item[key] for key in ROLL_MARKING_KEYS if key in item), None)
    return {'roll': roll, 'position': position, 'marking': _marking(marking)}


def provided_rolls(request):
    raw = next((request[key] for key in ROLL_LIST_KEYS if key in request), None)
    if raw is not None and isinstance(raw, Mapping):
        raw = [{'roll': roll, 'label': marking} for roll, marking in raw.items()]
    if raw is None and isinstance(request.get('label'), str):
        # A bag that reports a single marking may name it directly.
        raw = [{'roll': request.get('roll', '1'), 'label': request['label']}]
    if raw is None:
        raw = []
    if not isinstance(raw, (list, tuple)):
        raise ValueError('rolls must be a list of markings or roll objects')
    if len(raw) > 100:
        raise ValueError('a bag may carry at most 100 rolls')
    rolls = [_item(item, position) for position, item in enumerate(raw, 1)]

    supplements = request.get('supplements')
    if supplements is not None:
        if isinstance(supplements, Mapping):
            entries = [{'roll': key, 'label': value} for key, value in supplements.items()]
        elif isinstance(supplements, (list, tuple)):
            entries = list(supplements)
        else:
            raise ValueError('supplements must be an object or a list of roll objects')
        for position, item in enumerate(entries, len(rolls) + 1):
            rolls.append(_item(item, position))

    seen = set()
    for item in rolls:
        if item['roll'] in seen:
            raise ValueError(f'duplicate roll {item["roll"]!r} in bag request')
        seen.add(item['roll'])
    return rolls


def merge_rolls(provided, stored):
    """Merge a rerun with the rolls already known for this bag.

    A supplement may name only the roll being completed.  Rolls that are not
    mentioned keep their stored marking and position, so sending less data
    never drops a record.  A supplied marking overrides the stored one.
    """
    by_roll = {row['roll']: dict(row) for row in stored}
    next_position = max((row['position'] for row in stored), default=0) + 1
    for item in provided:
        previous = by_roll.get(item['roll'])
        if previous is None:
            by_roll[item['roll']] = {'roll': item['roll'], 'position': next_position,
                                     'marking': item['marking']}
            next_position += 1
        else:
            by_roll[item['roll']] = {
                'roll': item['roll'],
                'position': previous['position'],
                'marking': item['marking'] if item['marking'] is not None else previous.get('marking'),
            }
    return sorted(by_roll.values(), key=lambda row: (row['position'], row['roll']))


def roll_request(request, marking, at):
    """Build the request for one roll.

    Only per-roll routing fields are forwarded.  Bag plumbing and sibling
    markings are deliberately absent so a sibling cannot supply a missing
    token or widen the route.
    """
    result = {'label': marking, 'at': at}
    for key in ('lab', 'dpi', 'frames'):
        if request.get(key) is not None:
            result[key] = request[key]
    return result


def ticket_of(context):
    final = (context or {}).get('lab_ticket') or {}
    if final.get('items') and final.get('label'):
        return final
    return None


def diagnose(bag, roll, marking, context):
    """Explain why a roll cannot yet be given a work order."""
    if not marking:
        missing = ['roll_marking_missing']
        stage = 'bag_notation'
        reasons, unknown, blocked = {}, [], []
    else:
        context = context or {}
        checks = (
            ('bag_notation',
             lambda row: bool(row.get('items')) and row.get('width') is not None,
             'film_width_or_format_unknown'),
            ('lab_aliases', lambda row: bool(row.get('items')), 'no_known_process_marking'),
            ('process_graph', lambda row: bool(row.get('items')), 'no_process_route'),
            ('chemistry_options', lambda row: bool(row.get('items')), 'no_available_tray'),
            ('scan_constraints', lambda row: bool(row.get('items')), 'no_compatible_scanner'),
            ('lab_ticket', lambda row: bool(row.get('items')) and bool(row.get('label')),
             'no_active_ticket_template'),
        )
        missing, stage = ['work_order_not_ready'], 'lab_ticket'
        for channel, accepted, reason in checks:
            if not accepted(context.get(channel) or {}):
                missing, stage = [reason], channel
                break
        reasons = {}
        for channel in STAGES:
            for key, value in ((context.get(channel) or {}).get('reasons') or {}).items():
                reasons[key] = value
        unknown = list((context.get('lab_aliases') or {}).get('unknown') or [])
        blocked = list((context.get('lab_aliases') or {}).get('blocks') or [])

    signature = _digest(['pending', stage, missing, sorted(reasons.items()), unknown, blocked, marking])
    return {
        'id': _digest(['pending-note', bag, roll, signature])[:20],
        'bag': bag,
        'roll': roll,
        'marking': marking,
        'stage': stage,
        'reason': missing[0],
        'missing': missing,
        'note': '; '.join(missing),
        'reasons': reasons,
        'unknown': unknown,
        'blocked': blocked,
        'signature': signature,
    }


def plus_hours(at, hours):
    moment = datetime.fromisoformat(at) + timedelta(hours=hours)
    return moment.astimezone(timezone.utc).isoformat(timespec='microseconds')


def work_order(bag, roll, marking, context, ticket, at):
    key = ticket['items'][0]
    trays = (context.get('chemistry_options') or {}).get('trays') or {}
    turnaround = int((trays.get(key) or {}).get('turnaround') or 0)
    setup = dict(ticket.get('setup') or {})
    return {
        'id': _digest(['work-order', bag, roll])[:20],
        'bag': bag,
        'roll': roll,
        'marking': marking,
        'process': setup.get('process'),
        'tray': setup.get('tray'),
        'scanner': setup.get('scanner'),
        'label': ticket.get('label'),
        'desk': ticket.get('desk'),
        'setup': setup,
        'turnaround': turnaround,
        'turnaround_unit': 'hours',
        'issued_at': at,
        'ready_at': plus_hours(at, turnaround),
    }


def assemble(*, bag, release, rolls, evaluations, existing_orders, open_notes, closed_notes, at):
    """Turn per-roll evaluations into one bag verdict.

    ``release='roll'`` issues a work order as soon as its roll is verifiable.
    ``release='bag'`` holds every cleared roll until the whole bag is clear, so
    the single bag pickup time only exists once it can cover every roll.

    Returns the result plus the database writes the caller must apply:
    ``new_orders`` ``{roll: order}``, ``note_writes`` (open notes to insert or
    refresh), ``note_reopens`` (closed notes to reactivate) and
    ``note_closures`` ``[(roll, note_id, outcome)]``.
    """
    prepared = []
    for row in rolls:
        context = (evaluations.get(row['roll']) or {}).get('context')
        prepared.append({'row': row, 'context': context, 'ticket': ticket_of(context),
                         'existing': existing_orders.get(row['roll'])})
    everything_ready = all(item['existing'] or item['ticket'] for item in prepared)

    closed_by_signature = {}
    for note in closed_notes:
        closed_by_signature.setdefault((note['roll'], note['signature']), note)

    entries, new_orders = [], {}
    note_writes, note_reopens, note_closures = [], [], []
    settled = []

    for item in prepared:
        row, context, ticket, existing = item['row'], item['context'], item['ticket'], item['existing']
        roll, marking = row['roll'], row['marking']
        open_note = open_notes.get(roll)
        current = None

        if existing:
            status, order = 'issued', existing
        elif ticket and (release == 'roll' or everything_ready):
            status = 'issued'
            order = work_order(bag, roll, marking, context, ticket, at)
            new_orders[roll] = order
        elif ticket:
            status, order = 'held', None
        else:
            status, order = 'pending', None
            current = diagnose(bag, roll, marking, context)
            if open_note and open_note.get('signature') == current['signature']:
                current = dict(open_note)
            else:
                if open_note:
                    note_closures.append((roll, open_note['id'], 'superseded'))
                    settled.append(dict(open_note, closed=at, outcome='superseded'))
                previous = closed_by_signature.get((roll, current['signature']))
                if previous:
                    note_reopens.append(dict(previous, reopened=at))
                    current = dict(previous)
                else:
                    current['observed'] = at
                    note_writes.append(dict(current))

        if status != 'pending' and open_note:
            outcome = 'work_order_issued' if status == 'issued' else 'held_for_bag'
            note_closures.append((roll, open_note['id'], outcome))
            settled.append(dict(open_note, closed=at, outcome=outcome))

        entries.append({
            'roll': roll,
            'marking': marking,
            'status': status,
            'work_order': order,
            'work_order_id': order['id'] if order else None,
            'pending': current if status == 'pending' else None,
            'pending_reason': current['reason'] if status == 'pending' else None,
            'ticket': None if not ticket else {'label': ticket.get('label'), 'desk': ticket.get('desk'),
                                               'setup': ticket.get('setup')},
            'reasons': dict((context or {}).get('lab_ticket', {}).get('reasons') or {}),
            'trace': (evaluations.get(roll) or {}).get('decision', {}).get('trace', []),
        })

    orders = [entry['work_order'] for entry in entries if entry['work_order']]
    pending = [entry['pending'] for entry in entries if entry['pending']]
    complete = all(entry['work_order'] for entry in entries)
    issued_rolls = [entry['roll'] for entry in entries if entry['work_order']]
    awaiting = [entry['roll'] for entry in entries if not entry['work_order']]

    # The one bag pickup is never earlier than the slowest issued roll.  With
    # no issued roll there is nothing to promise yet, so it stays empty; a
    # whole-bag policy simply withholds new orders until every roll clears.
    pickup_at = max((order['ready_at'] for order in orders), default=None)
    covers = issued_rolls

    if complete:
        state = 'complete'
    elif issued_rolls:
        state = 'partial'
    elif any(entry['status'] == 'held' for entry in entries):
        state = 'held'
    else:
        state = 'pending'

    result = {
        'bag': bag,
        'release': release,
        'state': state,
        'complete': complete,
        'rolls': entries,
        'work_orders': orders,
        'pending': pending,
        'pickup_at': pickup_at,
        'pickup': {'at': pickup_at, 'policy': release, 'covers': covers,
                   'awaiting': awaiting, 'complete': complete},
        'resolved': settled,
        'unscheduled': awaiting,
    }
    return result, new_orders, note_writes, note_reopens, note_closures
