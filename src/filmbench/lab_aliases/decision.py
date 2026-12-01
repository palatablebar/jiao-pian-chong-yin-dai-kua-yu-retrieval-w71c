from collections import defaultdict

from ..semantics import outcome, text


def aliases(rows, lab):
    index = defaultdict(list)
    for item in rows:
        if item['lab'] in (lab, '*') and 0 < item['certainty'] <= 100:
            index[item['label']].append(item)
    return index


def translate(tokens, index, lab):
    resolved, unknown = set(), []
    for token in tokens:
        options = index[token]
        priority = lambda item: (item['lab'] == lab, item['certainty'])
        if not options:
            unknown.append(token)
            continue
        best = max(map(priority, options))
        choices = {entry['process'] for entry in options if priority(entry) == best}
        if len(choices) == 1:
            resolved.update(choices)
        else:
            unknown.append(token)
    return resolved, unknown


def evaluate(rows, request, upstream, at):
    marking = upstream['bag_notation']
    lab = text(request, 'lab')
    rules = aliases(rows, lab)
    process, unknown = translate(marking['items'], rules, lab)
    excluded, unresolved_exclusions = translate(marking['excluded'], rules, lab)
    reasons = dict(marking['reasons'])
    if unresolved_exclusions:
        reasons['negation'] = 'unresolved_process_exclusion'
        process.clear()
    return outcome(sorted(process - excluded), reasons=reasons, unknown=unknown, blocks=sorted(excluded),
                   width=marking['width'], lab=lab)
