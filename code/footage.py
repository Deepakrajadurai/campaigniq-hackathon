"""Positive frame observations from original masters, independently of ad IDs."""
# Absolute master times in ms. Both GitHub cuts use the very same file.
FRAMES={
    'a450e4b6986e41abbc189f42bc1f6349a63299963027c97182cbab11582fe971':
        {'green sweater without laptop':(0,1000,2000,2794,2870)},
    '10992cfb1827925cf34289d6e01a79e6822657451ac396ec366e75e441a21367':
        {'presenter behind open laptop':(0,1000,2000,2920)},
    '5e0c05a82654b7e849ee608daa722e14d84a08e5d118cfaf3e4f3580008ce6d0':
        {'setup with trigger and schedule':(3700,4700,5700),
         'draft with Highlights':(10700,11500)}
}


def requested(text):
    text=text.casefold()
    if 'green-sweater discussion' in text and 'laptop out of frame' in text:
        return 'green sweater without laptop'
    if 'presenter visibly at an open laptop' in text:
        return 'presenter behind open laptop'
    if 'automation setup dialog' in text and 'trigger fields' in text:
        return 'setup with trigger and schedule'
    if 'generated draft' in text and 'highlights section' in text:
        return 'draft with Highlights'


def observed(sha,segments):
    return {scene:[stamp for stamp in times if any(
                segment['segment_start_ms']<=stamp<segment['segment_end_ms'] for segment in segments)]
            for scene,times in FRAMES.get(sha,{}).items()}
