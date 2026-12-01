from copy import deepcopy

from filmbench.chemistry_options.service import inspect, materialize, run
from filmbench.runtime import instant


ROWS = [{'id': 'c41-tray',
  'process': 'c41-standard',
  'lab': 'pier',
  'tray': 'c41a',
  'available': True,
  'frames': 48,
  'turnaround': 2},
 {'id': 'color-hand',
  'process': 'color-hand',
  'lab': 'pier',
  'tray': 'hand1',
  'available': True,
  'frames': 40,
  'turnaround': 8},
 {'id': 'slide-tray',
  'process': 'e6-low',
  'lab': 'pier',
  'tray': 'e6a',
  'available': True,
  'frames': 40,
  'turnaround': 5}]
UPSTREAM = {'process_graph': {'items': ['c41-standard', 'color-hand'],
                   'reasons': {},
                   'steps': {'c41-standard': 1, 'color-hand': 1},
                   'lab': 'pier',
                   'width': 35}}
QUERY = {'label': 'Ｃ－４１ colour 35mm no push', 'lab': 'pier', 'dpi': 2400, 'at': '2026-12-01T08:00:00Z'}
AT = instant(QUERY['at'])
EXPECTED = {'items': ['c41-tray', 'color-hand']}


def test_current_chemistry_options_decision_matches_reference():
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
    accepted, rejected = materialize([], [dict(ROWS[0], process=None), *ROWS[1:]], allow_remove=False)
    assert {row['id'] for row in accepted} == {row['id'] for row in ROWS[1:]}
    assert len(rejected) == 1
    assert rejected[0]['row'] == 1
    assert rejected[0]['reason'].startswith('process:')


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


def test_high_speed_tray_is_filtered_when_frames_exceed_capacity():
    rows, request, upstream = deepcopy((ROWS, QUERY, UPSTREAM))
    request["frames"] = 49
    decision = inspect(rows, request, upstream, AT)['decision']
    assert decision["items"] == []
    assert decision["reasons"]["c41-tray"] == "insufficient_tray_capacity"
