from ..semantics import categories, magnitudes, page_records, toggles, update_impact, use_filters
from .contracts import Field, live


def lab_aliases_distribution(records):
    snapshot = {}
    label_samples = (item['label'] for item in records)
    snapshot['label'] = categories(label_samples)
    process_samples = (item['process'] for item in records)
    snapshot['process'] = categories(process_samples)
    lab_samples = (item['lab'] for item in records)
    snapshot['lab'] = categories(lab_samples)
    certainty_samples = (item['certainty'] for item in records)
    snapshot['certainty'] = magnitudes(certainty_samples)
    return snapshot


def review(previous, proposed):
    impact = update_impact(previous, proposed, metrics=lab_aliases_distribution)
    impact["prior_warnings"] = lab_aliases_warnings(previous)
    impact["current_warnings"] = lab_aliases_warnings(proposed)
    return impact


def lab_aliases_warnings(entries):
    warnings = []
    for entry in entries:
        signals = []
        if not 0 < entry['certainty'] <= 100:
            signals.append('film_alias_confidence_invalid')
        if not any(character.isalnum() for character in entry['label']):
            signals.append('unrecognizable_film_token')
        if '/' in entry['process']:
            signals.append('unsupported_multi_process_alias')
        if signals:
            warnings.append({'id': entry['id'], 'conditions': signals})
    return warnings


def lab_aliases_filters(record, query):
    if 'label' in query and record.get('label') != query['label']:
        return False
    if 'process' in query and record.get('process') != query['process']:
        return False
    if 'lab' in query and record.get('lab') != query['lab']:
        return False
    if 'certainty_minimum' in query:
        threshold = query['certainty_minimum']
        if 'certainty' not in record or record['certainty'] < threshold:
            return False
    if 'certainty_maximum' in query:
        threshold = query['certainty_maximum']
        if 'certainty' not in record or record['certainty'] > threshold:
            return False
    return True


def normalize_lab_aliases_filters(options):
    filters = {}
    if 'label' in options:
        filters['label'] = Field('label', 'text', True).parse(options['label'])
    if 'process' in options:
        filters['process'] = Field('process', 'text', True).parse(options['process'])
    if 'lab' in options:
        filters['lab'] = Field('lab', 'text', True).parse(options['lab'])
    if 'certainty_minimum' in options:
        filters['certainty_minimum'] = Field('certainty_minimum', 'integer', True).parse(options['certainty_minimum'])
    if 'certainty_maximum' in options:
        filters['certainty_maximum'] = Field('certainty_maximum', 'integer', True).parse(options['certainty_maximum'])
    if 'certainty_minimum' in filters and 'certainty_maximum' in filters:
        if filters['certainty_minimum'] > filters['certainty_maximum']:
            raise ValueError('certainty:invalid_range')
    return filters


def browse(rows, options, at):
    offset, limit, after_id = use_filters(options, {
        'label',
        'process',
        'lab',
        'certainty_minimum',
        'certainty_maximum',
    })
    query = normalize_lab_aliases_filters(options)
    matching = [record for record in rows if live(record, at) and lab_aliases_filters(record, query)]
    return page_records(matching, offset, limit, after_id)
