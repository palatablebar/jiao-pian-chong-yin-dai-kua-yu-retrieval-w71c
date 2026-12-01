from ..semantics import categories, magnitudes, page_records, toggles, update_impact, use_filters
from .contracts import Field, live


def process_graph_distribution(records):
    snapshot = {}
    origin_samples = (item['origin'] for item in records)
    snapshot['origin'] = categories(origin_samples)
    target_samples = (item['target'] for item in records)
    snapshot['target'] = categories(target_samples)
    reversible_samples = (item['reversible'] for item in records)
    snapshot['reversible'] = toggles(reversible_samples)
    width_samples = (item['width'] for item in records)
    snapshot['width'] = magnitudes(width_samples)
    return snapshot


def review(previous, proposed):
    impact = update_impact(previous, proposed, metrics=process_graph_distribution)
    impact["prior_warnings"] = process_graph_warnings(previous)
    impact["current_warnings"] = process_graph_warnings(proposed)
    return impact


def process_graph_warnings(entries):
    warnings = []
    for entry in entries:
        signals = []
        if entry['origin'] == entry['target']:
            signals.append('self_referencing_film_process')
        if not 4 <= entry['width'] <= 200:
            signals.append('unsupported_film_width')
        if entry['target'] == '*':
            signals.append('process_group_marked_as_target')
        if signals:
            warnings.append({'id': entry['id'], 'conditions': signals})
    return warnings


def process_graph_filters(record, query):
    if 'origin' in query and record.get('origin') != query['origin']:
        return False
    if 'target' in query and record.get('target') != query['target']:
        return False
    if 'reversible' in query and record.get('reversible') != query['reversible']:
        return False
    if 'width_minimum' in query:
        threshold = query['width_minimum']
        if 'width' not in record or record['width'] < threshold:
            return False
    if 'width_maximum' in query:
        threshold = query['width_maximum']
        if 'width' not in record or record['width'] > threshold:
            return False
    return True


def normalize_process_graph_filters(options):
    filters = {}
    if 'origin' in options:
        filters['origin'] = Field('origin', 'text', True).parse(options['origin'])
    if 'target' in options:
        filters['target'] = Field('target', 'text', True).parse(options['target'])
    if 'reversible' in options:
        filters['reversible'] = Field('reversible', 'flag', True).parse(options['reversible'])
    if 'width_minimum' in options:
        filters['width_minimum'] = Field('width_minimum', 'integer', True).parse(options['width_minimum'])
    if 'width_maximum' in options:
        filters['width_maximum'] = Field('width_maximum', 'integer', True).parse(options['width_maximum'])
    if 'width_minimum' in filters and 'width_maximum' in filters:
        if filters['width_minimum'] > filters['width_maximum']:
            raise ValueError('width:invalid_range')
    return filters


def browse(rows, options, at):
    offset, limit, after_id = use_filters(options, {
        'origin',
        'target',
        'reversible',
        'width_minimum',
        'width_maximum',
    })
    query = normalize_process_graph_filters(options)
    matching = [record for record in rows if live(record, at) and process_graph_filters(record, query)]
    return page_records(matching, offset, limit, after_id)
