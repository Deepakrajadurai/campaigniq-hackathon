"""Request restrictions and binding of reviewed creative evidence."""
import hashlib
import json
import re
from datetime import date
from pathlib import Path


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,allow_nan=False,
                                     sort_keys=True,separators=(',',':')).encode()).hexdigest()


def asset_names(ad):
    return (ad['media_path'] or '').splitlines()


def creative_identity(ad,manifest):
    # The catalog has no separate asset_id. The relative catalog path identifies
    # a master. Gallery order and each content hash are part of the approval.
    return dict(campaign_id=ad['campaign_id'],ad_id=ad['ad_id'],
                assets=[dict(asset_id=p,sha256=manifest[p]) for p in asset_names(ad)],
                copy_sha256=fingerprint([ad['ad_copy'],ad['cta'],ad['ad_source'],ad['brand']]))


def inspect_asset(root,ad,manifest,approvals):
    approved=approvals.get(ad['ad_id'])
    if approved is None or approved!=creative_identity(ad,manifest):
        raise ValueError('Unapproved campaign, advertisement or asset binding for '+ad['ad_id'])
    paths=asset_names(ad)
    for name in paths:
        path=(Path(root)/name).resolve()
        if not path.is_relative_to(Path(root).resolve()) or hashlib.sha256(path.read_bytes()).hexdigest()!=manifest[name]:
            raise ValueError('Creative changed, review before use: '+name)
    return paths


def restrictions(request):
    """Recognize explicit rollout instructions independently of copy and test prices."""
    text=request['question']
    cutoff=date.fromisoformat(request['as_of'])
    end=date.fromisoformat(request['decision_deadline'])
    ids=r'(?:ad|scope)_\d+'
    blocked=set()
    only=set()
    global_reason=''
    for clause in re.split(r'[.!?;\n]+',text.lower()):
        clause=clause.strip()
        if not clause:
            continue
        dates=re.findall(r'\b\d{4}-\d\d-\d\d\b',clause)
        if dates and re.search(r'\b(?:booking|decision|placement|rollout|spend) deadline\b|\b(?:book|commit|spend) (?:it )?(?:by|before)\b',clause):
            end=min(end,*(date.fromisoformat(d) for d in dates))
        if dates and re.search(r'\b(?:placement|rollout|booking) (?:starts|opens|is available|effective) (?:on |from )?',clause):
            if min(date.fromisoformat(d) for d in dates)>end:
                global_reason='placement opens after the decision deadline'
        # Split distinct instructions without splitting a list of IDs.
        parts=re.split(r',?\s+(?:but|and|then)\s+(?=(?:only |please )?(?:book|fund|exclude|cancel|use|allow|keep|do not|do n.t|reserve)\b)',clause)
        for part in parts:
            mentions=set(re.findall(r'\b'+ids+r'\b',part))
            negative=re.search(r"\b(?:cancel(?:led|ed)?|exclud(?:e|ed)|ineligible|disallow(?:ed)?|withdrawn|revoked|blocked|unavailable|prohibited|not (?:allowed|approved|eligible|permitted)|do not (?:fund|use|book|run|spend|allocate|reserve)|must not (?:run|be funded|be used)|no (?:spend|budget) (?:for|on))\b",part)
            if negative and mentions:
                blocked.update(mentions)
            elif re.search(r'\b(?:cancel (?:the |all )?(?:campaign|bookings?|rollout|placements?)|(?:campaign|rollout|placement|booking) (?:is |has been )?cancell?ed|do not (?:spend|book|fund) (?:any|anything|either)|hold (?:the )?(?:entire|full) budget)\b',part):
                global_reason='rollout cancelled by client'
            elif mentions and re.search(r'\b(?:(?:only|exclusively) (?:fund|use|book|run|reserve)|(?:fund|use|book|run|reserve) only|only (?:approved |eligible )?(?:placement |ad )?(?:is )?(?:ad|scope)_\d+\b(?! only if))',part):
                only.update(mentions)
    if cutoff>end:
        global_reason='decision deadline has passed'
    return dict(blocked=sorted(blocked),only=sorted(only),deadline=end.isoformat(),hold=global_reason)


def restriction_reason(rules,ad,scope):
    if rules['hold']:
        return rules['hold']
    if ad in rules['blocked'] or scope in rules['blocked']:
        return 'excluded by client'
    for k in (ad,scope):
        required=[x for x in rules['only'] if x.split('_')[0]==k.split('_')[0]]
        if required and k not in required:
            return 'outside requested placement'
    return ''
