from ..semantics import categories, magnitudes, page_records, toggles, update_impact, use_filters
from .contracts import Field, live


def chemistry_options_distribution(records):
    snapshot = {}
    process_samples = (item['process'] for item in records)
    snapshot['process'] = categories(process_samples)
    lab_samples = (item['lab'] for item in records)
    snapshot['lab'] = categories(lab_samples)
    tray_samples = (item['tray'] for item in records)
    snapshot['tray'] = categories(tray_samples)
    available_samples = (item['available'] for item in records)
    snapshot['available'] = toggles(available_samples)
    frames_samples = (item['frames'] for item in records)
    snapshot['frames'] = magnitudes(frames_samples)
    turnaround_samples = (item['turnaround'] for item in records)
    snapshot['turnaround'] = magnitudes(turnaround_samples)
    return snapshot


def review(previous, proposed):
    impact = update_impact(previous, proposed, metrics=chemistry_options_distribution)
    impact["prior_warnings"] = chemistry_options_warnings(previous)
    impact["current_warnings"] = chemistry_options_warnings(proposed)
    return impact


def chemistry_options_warnings(entries):
    warnings = []
    for entry in entries:
        signals = []
        if entry['frames'] <= 0:
            signals.append('liquid_tray_cannot_hold_exposure')
        if entry['turnaround'] <= 0:
            signals.append('chemical_batch_has_no_due_time')
        if entry['frames'] > 120:
            signals.append('wide_tray_needs_handling_review')
        if signals:
            warnings.append({'id': entry['id'], 'conditions': signals})
    return warnings


def chemistry_options_filters(record, query):
    if 'process' in query and record.get('process') != query['process']:
        return False
    if 'lab' in query and record.get('lab') != query['lab']:
        return False
    if 'tray' in query and record.get('tray') != query['tray']:
        return False
    if 'available' in query and record.get('available') != query['available']:
        return False
    if 'frames_minimum' in query:
        threshold = query['frames_minimum']
        if 'frames' not in record or record['frames'] < threshold:
            return False
    if 'frames_maximum' in query:
        threshold = query['frames_maximum']
        if 'frames' not in record or record['frames'] > threshold:
            return False
    if 'turnaround_minimum' in query:
        threshold = query['turnaround_minimum']
        if 'turnaround' not in record or record['turnaround'] < threshold:
            return False
    if 'turnaround_maximum' in query:
        threshold = query['turnaround_maximum']
        if 'turnaround' not in record or record['turnaround'] > threshold:
            return False
    return True


def normalize_chemistry_options_filters(options):
    filters = {}
    if 'process' in options:
        filters['process'] = Field('process', 'text', True).parse(options['process'])
    if 'lab' in options:
        filters['lab'] = Field('lab', 'text', True).parse(options['lab'])
    if 'tray' in options:
        filters['tray'] = Field('tray', 'text', True).parse(options['tray'])
    if 'available' in options:
        filters['available'] = Field('available', 'flag', True).parse(options['available'])
    if 'frames_minimum' in options:
        filters['frames_minimum'] = Field('frames_minimum', 'integer', True).parse(options['frames_minimum'])
    if 'frames_maximum' in options:
        filters['frames_maximum'] = Field('frames_maximum', 'integer', True).parse(options['frames_maximum'])
    if 'frames_minimum' in filters and 'frames_maximum' in filters:
        if filters['frames_minimum'] > filters['frames_maximum']:
            raise ValueError('frames:invalid_range')
    if 'turnaround_minimum' in options:
        filters['turnaround_minimum'] = Field('turnaround_minimum', 'integer', True).parse(options['turnaround_minimum'])
    if 'turnaround_maximum' in options:
        filters['turnaround_maximum'] = Field('turnaround_maximum', 'integer', True).parse(options['turnaround_maximum'])
    if 'turnaround_minimum' in filters and 'turnaround_maximum' in filters:
        if filters['turnaround_minimum'] > filters['turnaround_maximum']:
            raise ValueError('turnaround:invalid_range')
    return filters


def browse(rows, options, at):
    offset, limit, after_id = use_filters(options, {
        'process',
        'lab',
        'tray',
        'available',
        'frames_minimum',
        'frames_maximum',
        'turnaround_minimum',
        'turnaround_maximum',
    })
    query = normalize_chemistry_options_filters(options)
    matching = [record for record in rows if live(record, at) and chemistry_options_filters(record, query)]
    return page_records(matching, offset, limit, after_id)
