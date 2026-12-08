"""Evidence-aware consolidation; contradictory actions remain visible for humans."""
import re
from collections import defaultdict

SEVERITY={'critical':3,'warning':2,'info':1,'pass':0}
def normalized(text):return ' '.join(re.findall(r'\w+',text.lower()))
def broker(results):
    groups={}; sources=defaultdict(list)
    for dimension,result in results.items():
        for gap in result.gaps:
            key=(gap.gap_type,gap.affected_entity_id or normalized(gap.description))
            sources[key].append({'dimension':dimension,'gap_id':gap.gap_id})
            if key not in groups or SEVERITY.get(gap.severity,0)>SEVERITY.get(groups[key].severity,0):groups[key]=gap
    ranked=[]
    entities=defaultdict(list)
    for key,gap in groups.items():
        evidence=len(set(gap.evidence_chunk_ids))
        strength='moderate' if evidence else 'insufficient'
        priority=SEVERITY.get(gap.severity,0)*10+min(evidence,5)
        ranked.append({'gap_id':gap.gap_id,'title':gap.gap_type.replace('_',' ').title(),'priority':priority,
            'evidence_strength':strength,'review_required':True,'source_findings':sources[key],
            'uncertainty':'Retrieved sources exist; inference still requires lecturer validation.' if evidence else 'No direct source supports this finding; confirm corpus completeness.',
            'alternatives':[gap.recommendation,'Check missing documents, planned independent study and lecturer intent before changing course content.']})
        if gap.affected_entity_id:entities[gap.affected_entity_id].append(gap)
    conflicts=[]
    for entity,gaps in entities.items():
        add=[g for g in gaps if re.search(r'\b(add|expand|raise|include)\b',g.recommendation,re.I)]
        remove=[g for g in gaps if re.search(r'\b(remove|reduce|exclude|lower)\b',g.recommendation,re.I)]
        if add and remove:
            conflicts.append({'entity_id':entity,'finding_ids':[g.gap_id for g in add+remove],
                'reason':'Recommendations suggest opposing actions for the same entity; lecturer adjudication required.'})
    return {'ranked_findings':sorted(ranked,key=lambda r:r['priority'],reverse=True),
        'possible_conflicts':conflicts,'duplicate_count':sum(len(v)-1 for v in sources.values()),
        'shared_subjects':shared_subjects(results),
        'policy':'No recommendation is accepted without an explicit lecturer decision.'}


_QUOTED=re.compile(r"(?:[Tt]opic|Thema) '(.+?)'")
def _subject(gap):
    """What a finding is about, comparable across checks: the course item's id, else a quoted topic name."""
    if gap.affected_entity_id:return ('id',str(gap.affected_entity_id))
    m=_QUOTED.search(gap.description or '')
    return ('topic',normalized(m.group(1))) if m else None

def shared_subjects(results):
    """The discussion step between the checks: findings of different checks about the same objective or topic are
    put side by side, so each check's result is read with the others'. Rules only, no model call. Two checks that
    both report a problem make it more likely to be real; one check alone stays a single finding."""
    seen=defaultdict(list)
    for dimension,result in results.items():
        for gap in result.gaps:
            key=_subject(gap)
            if key:seen[key].append({'dimension':dimension,'gap_id':gap.gap_id,'gap_type':gap.gap_type,'severity':gap.severity})
    shared=[]
    for key,items in seen.items():
        checks=sorted({i['dimension'] for i in items})
        if len(checks)<2:continue
        shared.append({'subject':key[1],'subject_kind':'course_item' if key[0]=='id' else 'topic','checks':checks,'findings':items,
            'note':f"{len(checks)} checks report a problem with the same item; read them together before deciding."})
    return sorted(shared,key=lambda s:len(s['checks']),reverse=True)
