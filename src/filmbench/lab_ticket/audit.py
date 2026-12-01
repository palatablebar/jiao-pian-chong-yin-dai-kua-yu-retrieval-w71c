from ..semantics import categories, magnitudes, page_records, toggles, update_impact, use_filters
from .contracts import Field, live


def lab_ticket_distribution(records):
    snapshot = {}
    process_samples = (item['process'] for item in records)
    snapshot['process'] = categories(process_samples)
    prefix_samples = (item['prefix'] for item in records)
    snapshot['prefix'] = categories(prefix_samples)
    desk_samples = (item['desk'] for item in records)
    snapshot['desk'] = categories(desk_samples)
    active_samples = (item['active'] for item in records)
    snapshot['active'] = toggles(active_samples)
    return snapshot


def review(previous, proposed):
    impact = update_impact(previous, proposed, metrics=lab_ticket_distribution)
    impact["prior_warnings"] = lab_ticket_warnings(previous)
    impact["current_warnings"] = lab_ticket_warnings(proposed)
    return impact


def lab_ticket_warnings(entries):
    warnings = []
    for entry in entries:
        signals = []
        if len(entry['prefix']) > 4 or not entry['prefix'].isalnum():
            signals.append('printed_label_prefix_invalid')
        if entry['active'] and entry['desk'] == '*':
            signals.append('active_template_missing_desk_key')
        if entry['active'] and entry['desk'] == 'manual-intake':
            signals.append('manual_route_marked_active')
        if signals:
            warnings.append({'id': entry['id'], 'conditions': signals})
    return warnings


def lab_ticket_filters(record, query):
    if 'process' in query and record.get('process') != query['process']:
        return False
    if 'prefix' in query and record.get('prefix') != query['prefix']:
        return False
    if 'desk' in query and record.get('desk') != query['desk']:
        return False
    if 'active' in query and record.get('active') != query['active']:
        return False
    return True


def normalize_lab_ticket_filters(options):
    filters = {}
    if 'process' in options:
        filters['process'] = Field('process', 'text', True).parse(options['process'])
    if 'prefix' in options:
        filters['prefix'] = Field('prefix', 'text', True).parse(options['prefix'])
    if 'desk' in options:
        filters['desk'] = Field('desk', 'text', True).parse(options['desk'])
    if 'active' in options:
        filters['active'] = Field('active', 'flag', True).parse(options['active'])
    return filters


def browse(rows, options, at):
    offset, limit, after_id = use_filters(options, {
        'process',
        'prefix',
        'desk',
        'active',
    })
    query = normalize_lab_ticket_filters(options)
    matching = [record for record in rows if live(record, at) and lab_ticket_filters(record, query)]
    return page_records(matching, offset, limit, after_id)
