from collections.abc import Mapping
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .runtime import Registry
from .bag_notation import service as bag_notation
from .lab_aliases import service as lab_aliases
from .process_graph import service as process_graph
from .chemistry_options import service as chemistry_options
from .scan_constraints import service as scan_constraints
from .lab_ticket import service as lab_ticket

TITLE = '胶片冲印袋跨语检索'
CHANNELS = {
    'bag_notation': bag_notation,
    'lab_aliases': lab_aliases,
    'process_graph': process_graph,
    'chemistry_options': chemistry_options,
    'scan_constraints': scan_constraints,
    'lab_ticket': lab_ticket,
}
SAMPLE = Path(__file__).resolve().parents[2] / 'sample_data' / 'operations.json'


def fixture():
    source = Path(os.environ.get('SERVICE_FIXTURE', SAMPLE))
    return json.loads(source.read_text(encoding='utf-8'))


def open_store(path=None):
    target = path or os.environ.get('SERVICE_DB', 'var/state.sqlite3')
    store = Registry(target, CHANNELS)
    store.provision(fixture())
    return store


def summarize(result):
    if result['status'] != 'served':
        return result
    return {'receipt': result.get('receipt'), 'result': result['result'],
            'versions': {stage['channel']: stage['revision'] for stage in result['trace']},
            'quarantined': {stage['channel']: stage['quarantined'] for stage in result['trace'] if stage['quarantined']}}


def bag_sample():
    source = Path(__file__).resolve().parents[2] / 'sample_data' / 'bag.json'
    return json.loads(source.read_text(encoding='utf-8'))


def demonstration():
    sample = fixture()
    with TemporaryDirectory(prefix='service-demo-') as directory:
        database = Path(directory) / 'decisions.sqlite'
        store = open_store(database)
        change = sample['change']
        channel = change['channel']
        baseline = store.decide(sample['request'])
        update = store.publish(channel, change['publication'])
        changed = open_store(database).decide(dict(sample['request'], at=change['after']))
        reversal = store.rollback(channel, change['rollback'])
        restored = open_store(database).decide(dict(sample['request'], at=change['restored']))
        dirty_request = sample['degraded']
        if not isinstance(dirty_request, Mapping):
            raise ValueError('degraded fixture must be a request object')
        degraded = store.decide(dirty_request)
        return {'service': TITLE, 'baseline': summarize(baseline), 'publication': update,
                'changed': summarize(changed), 'rollback': reversal,
                'restored': summarize(restored), 'degraded': summarize(degraded),
                'bag': demonstration_bag(store, bag_sample())}


def demonstration_bag(store, request):
    first = store.decide(request)
    complete = store.decide({'bag': first['bag'], 'at': first['at'],
                             'supplements': {request['rolls'][1]['roll']: request['rolls'][0]['label']}})
    return {'opened': summarize(first), 'completed': summarize(complete),
            'state': store.bag_state(first['bag'])}
