from ..semantics import outcome, text, words


def read_negation(tokens, rules):
    length = 0
    includes, exclusions = [], []
    for token in tokens:
        if token in rules:
            length = rules[token]
            continue
        if length:
            exclusions.append(token)
            length -= 1
        else:
            includes.append(token)
    return includes, exclusions, length


def evaluate(rows, request, upstream, at):
    label = text(request, 'label')
    controls = {row['trigger']: row['skip'] for row in rows
                if row['action'] == 'exclude' and 1 <= row['skip'] <= 3}
    includes, exclusions, dangling = read_negation(words(label), controls)
    widths = {int(token[:-2]) for token in includes if token.endswith('mm') and token[:-2].isdigit()}
    reasons = {'negation': 'missing_operand'} if dangling else {}
    if len(widths) != 1:
        reasons['format'] = 'format_unknown_or_conflicting'
    return outcome(dict.fromkeys(includes), reasons=reasons, width=next(iter(widths)) if len(widths) == 1 else None,
                   excluded=list(dict.fromkeys(exclusions)))
