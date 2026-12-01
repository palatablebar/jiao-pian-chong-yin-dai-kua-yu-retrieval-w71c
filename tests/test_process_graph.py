from copy import deepcopy

from filmbench.process_graph.service import inspect, materialize, run
from filmbench.runtime import instant


ROWS = [{'id': 'colour-normal', 'origin': 'color', 'target': 'c41-standard', 'reversible': False, 'width': 35},
 {'id': 'color-slow', 'origin': 'color', 'target': 'color-hand', 'reversible': False, 'width': 35},
 {'id': 'cross', 'origin': 'slide', 'target': 'e6-low', 'reversible': False, 'width': 35}]
UPSTREAM = {'lab_aliases': {'items': ['color'],
                 'reasons': {},
                 'unknown': ['35mm'],
                 'blocks': ['push'],
                 'width': 35,
                 'lab': 'pier'}}
QUERY = {'label': 'Ｃ－４１ colour 35mm no push', 'lab': 'pier', 'dpi': 2400, 'at': '2026-12-01T08:00:00Z'}
AT = instant(QUERY['at'])
EXPECTED = {'items': ['c41-standard', 'color-hand']}


def test_current_process_graph_decision_matches_reference():
    receipt = inspect(deepcopy(ROWS), QUERY, UPSTREAM, AT)
    assert receipt['evaluated'] == len(ROWS)
    assert receipt['rejected'] == []
    for key, value in EXPECTED.items():
        assert receipt['decision'][key] == value


def test_duplicate_identifiers_leave_previous_revision_intact():
    accepted, rejected = materialize(ROWS, [ROWS[0], dict(ROWS[0], operation='remove')], allow_remove=True)
    assert sorted(row['id'] for row in accepted) == sorted(row['id'] for row in ROWS)
    assert [item['reason'] for item in rejected] == ['ambiguous_identifier', 'ambiguous_identifier']


def test_invalid_supplier_value_is_quarantined_at_its_row():
    accepted, rejected = materialize([], [dict(ROWS[0], origin=None), *ROWS[1:]], allow_remove=False)
    assert {row['id'] for row in accepted} == {row['id'] for row in ROWS[1:]}
    assert len(rejected) == 1
    assert rejected[0]['row'] == 1
    assert rejected[0]['reason'].startswith('origin:')


def test_temporal_window_is_half_open():
    effective, _ = materialize([], [dict(row, ends=QUERY['at']) for row in ROWS], allow_remove=False)
    assert len(effective) == len(ROWS)
    assert run(effective, QUERY, UPSTREAM, AT) == run([], QUERY, UPSTREAM, AT)


def test_delta_withdrawal_removes_only_its_object():
    baseline, _ = materialize([], ROWS, allow_remove=False)
    removed = ROWS[0]['id']
    accepted, rejected = materialize(baseline, [{'id': removed, 'operation': 'remove'}], allow_remove=True)
    assert [row['id'] for row in accepted] == sorted(row['id'] for row in baseline if row['id'] != removed)
    unchanged, duplicate = materialize(accepted, [{'id': removed, 'operation': 'remove'}], allow_remove=True)
    assert rejected == []
    assert duplicate[0]['reason'] == 'unknown_withdrawal'
    assert unchanged == accepted


def test_cycle_and_explicit_exclusion_are_not_work_orders():
    rows, request, upstream = deepcopy((ROWS, QUERY, UPSTREAM))
    rows[0]["reversible"] = True
    upstream["lab_aliases"]["blocks"] = ["color-hand"]
    decision = inspect(rows, request, upstream, AT)['decision']
    assert decision["items"] == ["c41-standard"]
    assert decision["steps"] == {"c41-standard": 1}
