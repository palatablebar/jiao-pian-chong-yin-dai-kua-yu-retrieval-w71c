from ..semantics import categories, magnitudes, page_records, toggles, update_impact, use_filters
from .contracts import Field, live


def scan_constraints_distribution(records):
    snapshot = {}
    process_samples = (item['process'] for item in records)
    snapshot['process'] = categories(process_samples)
    scanner_samples = (item['scanner'] for item in records)
    snapshot['scanner'] = categories(scanner_samples)
    width_samples = (item['width'] for item in records)
    snapshot['width'] = magnitudes(width_samples)
    max_dpi_samples = (item['max_dpi'] for item in records)
    snapshot['max_dpi'] = magnitudes(max_dpi_samples)
    online_samples = (item['online'] for item in records)
    snapshot['online'] = toggles(online_samples)
    return snapshot


def review(previous, proposed):
    impact = update_impact(previous, proposed, metrics=scan_constraints_distribution)
    impact["prior_warnings"] = scan_constraints_warnings(previous)
    impact["current_warnings"] = scan_constraints_warnings(proposed)
    return impact


def scan_constraints_warnings(entries):
    warnings = []
    for entry in entries:
        signals = []
        if entry['max_dpi'] <= 0:
            signals.append('negative_scanner_optical_resolution')
        if not 4 <= entry['width'] <= 200:
            signals.append('scanner_width_unsupported')
        if entry['max_dpi'] > 10000:
            signals.append('advertised_resolution_exceeds_workflow_range')
        if signals:
            warnings.append({'id': entry['id'], 'conditions': signals})
    return warnings


def scan_constraints_filters(record, query):
    if 'process' in query and record.get('process') != query['process']:
        return False
    if 'scanner' in query and record.get('scanner') != query['scanner']:
        return False
    if 'width_minimum' in query:
        threshold = query['width_minimum']
        if 'width' not in record or record['width'] < threshold:
            return False
    if 'width_maximum' in query:
        threshold = query['width_maximum']
        if 'width' not in record or record['width'] > threshold:
            return False
    if 'max_dpi_minimum' in query:
        threshold = query['max_dpi_minimum']
        if 'max_dpi' not in record or record['max_dpi'] < threshold:
            return False
    if 'max_dpi_maximum' in query:
        threshold = query['max_dpi_maximum']
        if 'max_dpi' not in record or record['max_dpi'] > threshold:
            return False
    if 'online' in query and record.get('online') != query['online']:
        return False
    return True


def normalize_scan_constraints_filters(options):
    filters = {}
    if 'process' in options:
        filters['process'] = Field('process', 'text', True).parse(options['process'])
    if 'scanner' in options:
        filters['scanner'] = Field('scanner', 'text', True).parse(options['scanner'])
    if 'width_minimum' in options:
        filters['width_minimum'] = Field('width_minimum', 'integer', True).parse(options['width_minimum'])
    if 'width_maximum' in options:
        filters['width_maximum'] = Field('width_maximum', 'integer', True).parse(options['width_maximum'])
    if 'width_minimum' in filters and 'width_maximum' in filters:
        if filters['width_minimum'] > filters['width_maximum']:
            raise ValueError('width:invalid_range')
    if 'max_dpi_minimum' in options:
        filters['max_dpi_minimum'] = Field('max_dpi_minimum', 'integer', True).parse(options['max_dpi_minimum'])
    if 'max_dpi_maximum' in options:
        filters['max_dpi_maximum'] = Field('max_dpi_maximum', 'integer', True).parse(options['max_dpi_maximum'])
    if 'max_dpi_minimum' in filters and 'max_dpi_maximum' in filters:
        if filters['max_dpi_minimum'] > filters['max_dpi_maximum']:
            raise ValueError('max_dpi:invalid_range')
    if 'online' in options:
        filters['online'] = Field('online', 'flag', True).parse(options['online'])
    return filters


def browse(rows, options, at):
    offset, limit, after_id = use_filters(options, {
        'process',
        'scanner',
        'width_minimum',
        'width_maximum',
        'max_dpi_minimum',
        'max_dpi_maximum',
        'online',
    })
    query = normalize_scan_constraints_filters(options)
    matching = [record for record in rows if live(record, at) and scan_constraints_filters(record, query)]
    return page_records(matching, offset, limit, after_id)
