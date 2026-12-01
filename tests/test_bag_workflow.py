import json

import pytest

from filmbench.runtime import Conflict, digest
from filmbench.workflow import fixture, open_store


GOOD = 'Ｃ－４１ colour 35mm no push'
BAD = 'mystery unmarked 35mm'


def bag(number, rolls, **extra):
    return {'bag': number, 'lab': 'pier', 'dpi': 2400, 'at': '2026-12-01T08:00:00Z',
            'rolls': [{'roll': roll, 'label': label} for roll, label in rolls], **extra}


def statuses(decision):
    return {entry['roll']: entry['status'] for entry in decision['result']['rolls']}


def test_each_roll_is_routed_by_its_own_marking(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    decision = store.decide(bag('B-1', [('r1', GOOD), ('r2', 'mystery unmarked 35mm')]))
    assert decision['status'] == 'served'
    assert statuses(decision) == {'r1': 'issued', 'r2': 'pending'}
    issued = next(entry for entry in decision['result']['rolls'] if entry['roll'] == 'r1')
    # A sibling's tokens never widen or fill in this roll's route.
    assert issued['work_order']['process'] == 'c41-standard'
    pending = next(entry for entry in decision['result']['rolls'] if entry['roll'] == 'r2')
    assert pending['pending_reason'] == 'no_known_process_marking'
    assert 'mystery' in pending['pending']['unknown']


def test_missing_width_is_not_borrowed_from_a_sibling(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    decision = store.decide(bag('B-width', [('r1', GOOD), ('r2', 'Ｃ－４１ colour no push')]))
    assert statuses(decision) == {'r1': 'issued', 'r2': 'pending'}
    pending = next(entry for entry in decision['result']['rolls'] if entry['roll'] == 'r2')
    assert pending['pending']['stage'] == 'bag_notation'
    assert pending['pending_reason'] == 'film_width_or_format_unknown'


def test_pickup_time_covers_the_slowest_issued_roll(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    decision = store.decide(bag('B-slow', [('r1', GOOD), ('r2', GOOD)]))
    orders = decision['result']['work_orders']
    assert decision['result']['complete']
    assert decision['result']['pickup_at'] == max(order['ready_at'] for order in orders)
    assert set(decision['result']['pickup']['covers']) == {'r1', 'r2'}


def test_pending_note_is_kept_and_rerun_does_not_duplicate_orders(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    request = bag('B-rerun', [('r1', GOOD), ('r2', BAD)])
    first = store.decide(request)
    second = store.decide(request)
    assert first['result']['rolls'][0]['work_order_id'] == second['result']['rolls'][0]['work_order_id']
    assert len(store.bag_state('B-rerun')['work_orders']) == 1
    open_notes = store.bag_state('B-rerun')['pending']
    assert [(note['roll'], note['reason']) for note in open_notes] == [
        ('r2', 'no_known_process_marking')]


def test_supplement_completes_a_roll_without_reissuing_the_first(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    first = store.decide(bag('B-supp', [('r1', GOOD), ('r2', BAD)]))
    issued_id = first['result']['rolls'][0]['work_order_id']

    # Rerunning the same bag with only the corrected roll must reuse the first.
    complete = store.decide({'bag': 'B-supp', 'lab': 'pier', 'dpi': 2400, 'at': '2026-12-01T09:00:00Z',
                             'supplements': {'r2': GOOD}})
    assert complete['result']['complete']
    assert complete['result']['rolls'][0]['work_order_id'] == issued_id
    assert statuses(complete) == {'r1': 'issued', 'r2': 'issued'}

    state = store.bag_state('B-supp')
    assert len(state['work_orders']) == 2
    assert state['pending'] == []
    assert all(note['outcome'] == 'work_order_issued' for note in state['resolved'])


def test_a_roll_still_missing_its_note_is_not_lost_after_repair(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    store.decide(bag('B-keep', [('r1', GOOD), ('r2', BAD)]))
    # Add a fresh roll that is also unreadable; the old r2 note must survive.
    later = store.decide({'bag': 'B-keep', 'lab': 'pier', 'dpi': 2400, 'at': '2026-12-01T09:00:00Z',
                          'supplements': {'r3': 'mystery unmarked 35mm'}})
    assert statuses(later)['r3'] == 'pending'
    notes = store.bag_state('B-keep')['pending']
    assert {note['roll'] for note in notes} == {'r2', 'r3'}


def test_whole_bag_release_holds_every_roll_until_all_clear(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    held = store.decide(bag('B-hold', [('r1', GOOD), ('r2', BAD)], release='bag'))
    assert held['result']['state'] == 'held'
    assert held['result']['work_orders'] == []
    assert held['result']['pickup_at'] is None
    assert store.bag_state('B-hold')['work_orders'] == []

    complete = store.decide({'bag': 'B-hold', 'lab': 'pier', 'dpi': 2400,
                             'at': '2026-12-01T09:00:00Z', 'release': 'bag',
                             'supplements': {'r2': GOOD}})
    assert complete['result']['state'] == 'complete'
    assert len(complete['result']['work_orders']) == 2
    assert complete['result']['pickup_at'] is not None


def test_whole_bag_rerun_keeps_previous_commitment_when_one_roll_stays_issued(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    # A roll issued under the default policy keeps its promise even if the bag
    # later flips to whole-bag release while another roll is still pending.
    first = store.decide(bag('B-flip', [('r1', GOOD)]))
    assert first['result']['pickup_at'] is not None
    later = store.decide({'bag': 'B-flip', 'at': '2026-12-01T09:00:00Z', 'release': 'bag',
                          'supplements': {'r2': BAD}})
    assert later['result']['state'] == 'partial'
    assert later['result']['pickup_at'] == first['result']['pickup_at']
    assert statuses(later) == {'r1': 'issued', 'r2': 'pending'}


def test_bag_receipt_is_replayable_and_carries_every_roll(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    decision = store.decide(bag('B-receipt', [('r1', GOOD), ('r2', BAD)]))
    stored = store.receipt(decision['receipt'])
    assert stored == decision
    assert {entry['roll'] for entry in stored['result']['rolls']} == {'r1', 'r2'}
    assert stored['result']['pickup_at'] is not None


def test_duplicate_roll_identifiers_are_refused(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    with pytest.raises(ValueError, match='duplicate roll'):
        store.decide(bag('B-dup', [('r1', GOOD), ('r1', GOOD)]))


def test_rewriting_the_marking_of_an_issued_roll_is_refused(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    store.decide(bag('B-guard', [('r1', GOOD)]))
    with pytest.raises(Conflict, match='already has a work order'):
        store.decide({'bag': 'B-guard', 'at': '2026-12-01T09:00:00Z',
                      'supplements': {'r1': 'Ｃ－４１ colour 35mm push'}})


def test_supplement_with_unknown_fields_does_not_change_existing_route(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    first = store.decide(bag('B-isolate', [('r1', GOOD), ('r2', BAD)]))
    store.decide({'bag': 'B-isolate', 'lab': 'pier', 'dpi': 2400, 'at': '2026-12-01T09:00:00Z',
                  'supplements': {'r2': GOOD}})
    replay = store.decide(bag('B-isolate', [('r1', GOOD), ('r2', GOOD)]))
    snapshot = {entry['roll']: entry['work_order'] for entry in replay['result']['rolls']}
    assert snapshot['r1'] == first['result']['rolls'][0]['work_order']
    assert digest(snapshot['r1']['setup']) == digest(first['result']['rolls'][0]['work_order']['setup'])


def test_rerun_by_bag_number_reuses_stored_lab_and_rolls(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    first = store.decide(bag('B-only', [('r1', GOOD), ('r2', BAD)]))
    resumed = store.decide({'bag': 'B-only', 'at': '2026-12-01T09:00:00Z'})
    assert statuses(resumed) == statuses(first)
    assert resumed['result']['rolls'][0]['work_order_id'] == first['result']['rolls'][0]['work_order_id']


def test_alternate_marking_supersedes_then_reopens_the_same_note(tmp_path):
    store = open_store(tmp_path / 'state.sqlite')
    store.decide({'bag': 'B-note', 'lab': 'pier', 'dpi': 2400, 'at': '2026-12-01T08:00:00Z',
                  'rolls': [{'roll': 'r1', 'label': BAD}]})
    store.decide({'bag': 'B-note', 'at': '2026-12-01T09:00:00Z',
                  'supplements': {'r1': 'Ｃ－４１ colour no push'}})
    state = store.bag_state('B-note')
    assert [(note['roll'], note['reason'], note['outcome']) for note in state['resolved']] == [
        ('r1', 'no_known_process_marking', 'superseded')]
    assert [(note['roll'], note['reason']) for note in state['pending']] == [
        ('r1', 'film_width_or_format_unknown')]

    before = len(state['pending'])
    reopened = store.decide({'bag': 'B-note', 'at': '2026-12-01T10:00:00Z',
                             'supplements': {'r1': BAD}})
    assert reopened['result']['rolls'][0]['pending']['reason'] == 'no_known_process_marking'
    state = store.bag_state('B-note')
    # The older BAD note is reactivated in place, so no second copy appears.
    assert len(state['pending']) == before
    assert [(note['roll'], note['reason']) for note in state['pending']] == [
        ('r1', 'no_known_process_marking')]
    assert [(note['roll'], note['outcome']) for note in state['resolved']] == [
        ('r1', 'superseded')]

