from copy import deepcopy

from filmbench.lab_aliases.service import inspect, materialize, run
from filmbench.runtime import instant


ROWS = [{'id': 'c41', 'label': 'c-41', 'process': 'color', 'lab': 'pier', 'certainty': 100},
 {'id': 'colour', 'label': 'colour', 'process': 'color', 'lab': '*', 'certainty': 75},
 {'id': 'push', 'label': 'push', 'process': 'push', 'lab': '*', 'certainty': 90}]
UPSTREAM = {'bag_notation': {'items': ['c-41', 'colour', '35mm'], 'reasons': {}, 'width': 35, 'excluded': ['push']}}
QUERY = {'label': 'Ｃ－４１ colour 35mm no push', 'lab': 'pier', 'dpi': 2400, 'at': '2026-12-01T08:00:00Z'}
AT = instant(QUERY['at'])
EXPECTED = {'items': ['color'], 'blocks': ['push']}


def test_current_lab_aliases_decision_matches_reference():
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
    accepted, rejected = materialize([], [dict(ROWS[0], label=None), *ROWS[1:]], allow_remove=False)
    assert {row['id'] for row in accepted} == {row['id'] for row in ROWS[1:]}
    assert len(rejected) == 1
    assert rejected[0]['row'] == 1
    assert rejected[0]['reason'].startswith('label:')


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


def test_same_label_can_mean_different_process_at_two_labs():
    rows, request, upstream = deepcopy((ROWS, QUERY, UPSTREAM))
    request["lab"] = "uptown"
    rows[1]["process"] = "slide"
    decision = inspect(rows, request, upstream, AT)['decision']
    assert decision["items"] == ["slide"]
    assert decision["blocks"] == ["push"]
