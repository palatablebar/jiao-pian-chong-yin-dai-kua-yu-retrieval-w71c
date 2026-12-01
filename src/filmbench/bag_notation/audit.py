from ..semantics import categories, magnitudes, page_records, toggles, update_impact, use_filters
from .contracts import Field, live


def bag_notation_distribution(records):
    snapshot = {}
    trigger_samples = (item['trigger'] for item in records)
    snapshot['trigger'] = categories(trigger_samples)
    action_samples = (item['action'] for item in records)
    snapshot['action'] = categories(action_samples)
    skip_samples = (item['skip'] for item in records)
    snapshot['skip'] = magnitudes(skip_samples)
    return snapshot


def review(previous, proposed):
    impact = update_impact(previous, proposed, metrics=bag_notation_distribution)
    impact["prior_warnings"] = bag_notation_warnings(previous)
    impact["current_warnings"] = bag_notation_warnings(proposed)
    return impact


def bag_notation_warnings(entries):
    warnings = []
    for entry in entries:
        signals = []
        if not 1 <= entry['skip'] <= 3:
            signals.append('negation_window_invalid')
        if entry['action'] != 'exclude':
            signals.append('unrecognized_bag_operator')
        if len(entry['trigger'].split()) != 1:
            signals.append('bag_operator_is_multi_token')
        if signals:
            warnings.append({'id': entry['id'], 'conditions': signals})
    return warnings


def bag_notation_filters(record, query):
    if 'trigger' in query and record.get('trigger') != query['trigger']:
        return False
    if 'action' in query and record.get('action') != query['action']:
        return False
    if 'skip_minimum' in query:
        threshold = query['skip_minimum']
        if 'skip' not in record or record['skip'] < threshold:
            return False
    if 'skip_maximum' in query:
        threshold = query['skip_maximum']
        if 'skip' not in record or record['skip'] > threshold:
            return False
    return True


def normalize_bag_notation_filters(options):
    filters = {}
    if 'trigger' in options:
        filters['trigger'] = Field('trigger', 'text', True).parse(options['trigger'])
    if 'action' in options:
        filters['action'] = Field('action', 'text', True).parse(options['action'])
    if 'skip_minimum' in options:
        filters['skip_minimum'] = Field('skip_minimum', 'integer', True).parse(options['skip_minimum'])
    if 'skip_maximum' in options:
        filters['skip_maximum'] = Field('skip_maximum', 'integer', True).parse(options['skip_maximum'])
    if 'skip_minimum' in filters and 'skip_maximum' in filters:
        if filters['skip_minimum'] > filters['skip_maximum']:
            raise ValueError('skip:invalid_range')
    return filters


def browse(rows, options, at):
    offset, limit, after_id = use_filters(options, {
        'trigger',
        'action',
        'skip_minimum',
        'skip_maximum',
    })
    query = normalize_bag_notation_filters(options)
    matching = [record for record in rows if live(record, at) and bag_notation_filters(record, query)]
    return page_records(matching, offset, limit, after_id)
