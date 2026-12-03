from collections import Counter


def compile_result(frame, query, retrieved, decided):
    labels = Counter()
    response = []
    exposures = 0
    for decision in (*decided.allowed,*decided.withheld):
        exposures += 1
        if not decision.eligible:
            labels[decision.reason] += 1
        elif len(response) < frame.size:
            details, evidence = decision.hit.row, decision.hit
            row = {attr:details[attr] for attr in ('key','label','revision','group')}
            row.update(until=details['closes'],rank=len(response)+1)
            row.update(reason=decision.reason,score=round(decision.value,6),details={**decision.details})
            row['sources'] = list(evidence.routes)
            row['matched'] = list(evidence.overlap)
            response.append(row)
    if exposures != len(retrieved.hits):
        raise RuntimeError('one or more candidates lack a response record')
    matched = {term for outcome in response for term in outcome['matched']}
    window = set(query.positive)
    matched_count = len(matched.intersection(window))
    metrics = dict(considered=exposures,indexed=retrieved.pool_size,rendered=len(response),
                   eligible=exposures-sum(labels.values()),withheld=sum(labels.values()),
                   query_coverage=(matched_count/len(window)) if window else 0.0)
    return response,labels,metrics


from collections import Counter
from dataclasses import asdict

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy)
    receipt = {'status':'matched' if entries else 'insufficient_evidence', 'operation':'locate-matrix',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms), 'drawer_loan': drawer_loan(entries,metrics)}
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query):
    categories = {}
    for row in rows:
        categories.setdefault(row['group'],[]).append(row['key'])
    tag_frequency = {}
    for term in query.positive:
        tag_frequency[term] = sum(term in entry['matched'] for entry in rows)
    return {'by_group':categories, 'matched_terms':tag_frequency,
            'exact_arrivals':sum(bool(item['matched']) for item in rows)}


def drawer_loan(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    earliest_impression = min((line['details']['edition'] for line in issued if line['details'].get('edition') is not None),default=None)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    return {'earliest_impression':earliest_impression,'issued_by_group':scoped,'omitted_candidates':stat['eligible']-stat['rendered']}
