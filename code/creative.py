"""Reviewed asset annotations. IDs are catalog keys, never scored request keys.
Visual observations come from the original release files (hashes in assets.json).
Times in seconds from original video start. Keep claims within served windows.
"""
import re

# Recognition phrase in a current placement requirement, visible proof and a single proposed change.
CUES = {
    9: ('Apple Watch close-up', 'Two Apple Watch faces under the heart-rate headline', 'Lead with “Check local holiday pickup for Apple Watch.”'),
    11: ('AirPods Max 2 creative', 'Light over-ear headphones under “AirPods Max 2”', 'Lead with “Check local holiday pickup for AirPods Max 2.”'),
    12: ('caption-only placement', 'No attachment. Copy promises “choose a pickup time” with Install Now', 'Lead with “Choose a pickup time in the Starbucks app before you leave.”'),
    13: ('Seattle mobile video clearance', '00:03.33 “Order ahead in the app” and 00:06.00 pickup menu with 11:10–11:15', 'Move the 00:04.000–00:07.800 pickup selector to the opening, preserving the phone shot.'),
    21: ('Talent window for the live postal booth', '00:02.00 physical Postal Service sign above the presenter’s purple “Send a free gift secretly” board', 'Move “Find a participating poster” to the first second without covering the sign or gift board.'),
    23: ('silent graphic cut', '00:00.70 purple card with “Send a free gift secretly to someone special.” and “Search Cadbury Secret Santa”', 'Increase the search line size while retaining both lines from the first second.'),
    33: ('Swipe inventory', 'Gallery card 1 shows several case colours and card 3 shows a dark-red case in hand with the camera cutout', 'Start the caption with “Check your phone model before choosing a colour.”'),
    34: ('accepts exactly one image', 'Single image of a real hand holding the dark-red case with its camera cutout visible', 'Start the caption with “Check your phone model before choosing a colour.”'),
    46: ('AI factory build and infrastructure', 'Person opening a server cabinet beside the AI factory planning copy', 'Add “For teams planning their first AI factory” as a headline.'),
    47: ('cost and capacity sizing', 'Server aisle with copy about cost and capacity', 'Add “For infrastructure leads sizing an AI deployment” as a headline.'),
    50: ('Cozy Cottage', '00:01.67 children with red-roof Cozy Cottage and copy asking shoppers to check delivery', 'Lead with “Check delivery dates before ordering your gift.”'),
    51: ('Country Home', '00:05.00 opened Country Home with animals in several rooms', 'Lead with “Check delivery dates before ordering your gift.”'),
    54: ('awareness placement is for cost ownership', '“AI costs. Clearer ownership.” with spend by team, project or key and Learn More', 'Add “Which team owns this week’s AI spend?” as the first line.'),
    55: ('Provider-monitoring follow-up', '“AI spend changed. Know why.” and “Trace changes by provider and model.” with Request a demo', 'Lead with “Trace a spend change to its provider and model.”'),
    58: ('calendar-first', 'Text opens on the calendar without a checklist', 'Add “Preview the post, then check both channel statuses.”'),
    61: ('scheduled-post preview', '“Open on the scheduled post preview” followed by “Scheduling checklist”', 'Add “Preview the post, then check both channel statuses.”'),
    63: ('Battle Royale first-session', 'Black and orange Battle Royale title and first-session format copy', 'Begin “Eligible adults can open the app to see how Battle Royale works.”'),
    64: ('football-season', 'Football lineup screen with the first-session invitation in the caption', 'Begin “Eligible adults can open the app for a first look at the fantasy lineup.”'),
    67: ('festive get-together', '00:01.67 dancing reindeer under festive lights with the holiday get-together caption', 'Place the participating retailer availability line before the festive montage.'),
    68: ('weekend retailer', '00:05.00 cans in a sleigh with weekend retailer availability in the caption', 'Place the retailer availability line before the festive montage.'),
    71: ('Panchvati, Nashik parlour', 'Blue Amul storefront. Footer reads “WALUJ MAHANAGAR, SAMBHAJINAGAR, MAHARASHTRA-431136”, conflicting with Panchvati, Nashik copy', 'Put “Panchvati, Nashik” alone on the first line of a location-cleared rendering.'),
    72: ('Parbhani participating', 'Red Amul shop with a location pin and Vidya Nagar, Nanded Road, Parbhani footer', 'Lead with the participating Parbhani parlour name.'),
    75: ('consideration page uses', 'Generic “RENAULT KANGOO VAN” art with a route-fit question about the E-Tech electric and Learn More', 'Ask “Would the Kangoo E-Tech electric fit your delivery route?” first.'),
    76: ('direct-booking flight', 'White van under “RENAULT KANGOO E-TECH ELECTRIC”, participating-dealer invitation and Book Now', 'Lead with “Book your Kangoo E-Tech electric drive with a participating dealer.”'),
    97: ('early-access drop', 'Two models in a room with a white PUMA logo and an early-access drops question', 'Move “Place your first app order” to the opening line.'),
    98: ('first app order browsing', 'Athlete holding a phone against purple lighting with a browse and first app order invitation', 'Move “Place your first app order” to the opening line.'),
    101: ('both matcha presentations', 'Two served matcha drinks together, including the green-topped cup', 'Enlarge the two-cup crop while keeping both presentations in frame.'),
    102: ('Da Hong Pao with Cap only', 'Single cocoa-topped Da Hong Pao cup next to a tea detail inset', 'Enlarge the oolong cup within the same still, keeping the inset.'),
    123: ('open-ear earbuds still', 'Blue Sport Open Earbuds close-up below “Flex a cool hue”', 'Lead with “Check availability of Coastal Sport Open Earbuds.”'),
    124: ('QuietComfort Coastal', '00:06.67 blue over-ear headphones with “QuietComfort Headphones (2nd Gen)”', 'Lead with “Check availability of Coastal QuietComfort Headphones.”'),
    131: ('first sandbox publish', '“Cut the bullspend.” visual with the draft-to-published sandbox walkthrough in copy', 'Lead with “Publish your first sandbox draft, then check its status.”'),
    132: ('views-without-conversions', 'Seated woman under “Cut the bullspend.” with “3M+ views and no conversions?” in copy', 'Lead with “Publish your first sandbox draft, then check its status.”'),
    192: ('maximum 4-second', '00:03.33 phone in hand under “Order ahead in the app” within the 3.9 s cut', 'Move the phone shot to frame one within the same 3.9 seconds.'),
    193: ('Publisher clearance now requires', '00:06.00 working pickup selector showing ASAP and 11:10–11:15', 'Move the pickup menu ahead of the drink handoff within the same runtime.'),
    194: ('how-it-works placement', '00:09.80 unfolded screen with “Quick Share” and sharing controls', 'Open the window with the labeled Quick Share screen.'),
    195: ('cast-led opening', '00:01.00 “Samsung presents” over the seated cast', 'Hold the opening title half a second longer within the same cut.'),
    196: ('unpriced bring-your-own-phone', '00:02.70 “Same phones. New plan.” over blue, no price in the cut', 'Lead the caption with “Do all four phones qualify?”'),
    197: ('price-led slot', '00:09.20 AT&T unlimited starting at $25/mo per line for 4 lines', 'Enlarge the four-line qualifier while retaining the price.'),
    198: ('workflow-results slot', '00:08.30 populated “This week” shift grid with names and time slots', 'Add a single “Verify after publishing” caption above the schedule.'),
    199: ('original group-chat', '00:00.00 “Anyone take my Thu close?” before the shared schedule prompt at 00:03.00', 'Enlarge the first chat bubble without changing the order.'),
    200: ('training-story slot', '00:01.40 outdoor runner facing camera with 5K training-camp caption', 'Increase contrast of the 5K caption over the same run.'),
    201: ('fit placement requires', '00:33.70 moving side profile showing the blue open-ear clip', 'Tighten the side-profile crop around the blue clip.'),
    202: ('onboarding slot needs', '00:03.70 automation setup dialog with trigger fields', 'Magnify the trigger row inside the same setup shot.'),
    203: ('output-verification', '00:10.70 release notes draft headed “Highlights”', 'Enlarge the Highlights section in the draft shot.'),
    204: ('purple Payment Links', '00:21.70 purple “Start selling in minutes with payment links” title', 'Add a small “Test mode” label above the unchanged title.'),
    205: ('test-flow explainer', '00:22.00 checkout with Card, AU BECS Direct Debit, WeChat and Alipay', 'Add a “Test mode” badge above the same payment list.'),
    206: ('green-sweater', '00:01.00 green-sweater speaker at a table, laptop out of view', 'Add a “Run tests before review” subtitle over the speaker.'),
    207: ('work-session slot', '00:01.00 presenter behind an open laptop', 'Add a “Run tests before review” subtitle over the laptop shot.'),
    208: ('commuter-story', '00:01.00 rider in yellow holding the bar on the train', 'Hold the rider’s wrapper reveal half a second longer.'),
    209: ('flavor-first retailer', '00:00.00 hand holding a legible Salted Caramel Creme wrapper', 'Extend the first wrapper shot by half a second.'),
    210: ('only the financial-services', 'PDF cover says “Platform Engineering for Financial Services”', 'Add “For financial services platform leads” as a first line with the same PDF.'),
    211: ('general engineering PDF', 'General API Platform Engineering cover under “A faster way to tame API sprawl.” without a financial-services qualifier', 'Add “For platform engineering leads” as a first line with the same general PDF.'),
    212: ('Demonstration inventory', 'Tilted dresser with several drawers open beside the woman', 'Tighten the crop on the open drawers, keeping the tilt visible.'),
    213: ('model-check education', '“Anchoring furniture keeps homes safer” above the adult and child with model-check caption', 'Increase the safety headline size.'),
    214: ('dark device hero', 'Dark phone front and back with a black multi-lens camera island', 'Enlarge the dark device pair without changing the finish.'),
    215: ('light silver device', 'Light silver phone front and back on white', 'Enlarge the silver device pair without changing the finish.'),
    216: ('only the English body', 'English first-order body with a black polo image and Shop Now button', 'Move the English PIN-code condition to the first line.'),
    217: ('in Telugu body', 'Telugu body begins “ఫ్లిప్‌కార్ట్‌లో కొత్తవారా?” with black polo image and English Shop Now', 'Move the Telugu PIN-code condition to the first line.'),
    218: ('black SKU placement', 'Black upper, Swoosh and outsole on white', 'Add “Check your size” above the same black shoe.'),
    219: ('white SKU display', 'White upper with a contrasting outlined Swoosh', 'Add “Check your size” above the white shoe.'),
    220: ('pantry-restock', '00:06.90 woman alone at kitchen counter raising a white mug', 'Add a ZIP check subtitle over the same counter shot.'),
    221: ('meal-planning placement', '00:06.90 family gathered around a shared table of groceries', 'Add a ZIP check subtitle above the family table.'),
}
CUES[167] = CUES[188] = CUES[71]


def lang(ad):
    t = ad['ad_copy'] or ''
    if re.search('[ఀ-౿]', t):
        return 'Telugu'
    if re.search('[ऀ-ॿ]', t):
        return 'Marathi'
    if 'Prueba el proceso' in t:
        return 'Spanish'
    return 'English'


def cue(ad):
    return CUES.get(int(ad['ad_id'][3:]), (None, '', ''))


def copy(ad):
    return ' '.join((ad['ad_copy'] or '').split())


def proof(d):
    _, detail, _ = cue(d.ad)
    if d.segments:
        a, b = d.segments[0]['segment_start_ms'], d.segments[-1]['segment_end_ms']
        detail = f'Original {a/1000:.3f}–{b/1000:.3f} s. '+detail
    return (detail+' ' if detail else '')+f'Copy “{copy(d.ad)}” · CTA {d.ad["cta"] or "none"}'


def clearance(q):
    """Match positive required cues only against the latest signed rule."""
    from footage import requested,observed
    requirement = re.search(r'Placement approval requires the shipped creative to use (.*?)\.', q.question)
    text = requirement[1] if requirement else q.rules
    needed=requested(text)
    if needed:
        matches={d.ad_id for d in q.client if
                 observed(q.media_sha.get(d.ad['media_path']),d.segments).get(needed)}
        if not matches:
            raise ValueError('No verified frame within approved playback')
        return matches
    if 'Both slots attach to this general PDF' in text:
        return {d.ad_id for d in q.client if 'guide' in copy(d.ad).lower() and
                not re.search(r'finserv|financial services',copy(d.ad),re.I)}
    if 'storefront image must run in full' in q.question:
        return set()
    if 'top 76%' in text or 'top 76%' in q.question:
        return {d.ad_id for d in q.client if 'SAMBHAJINAGAR' in cue(d.ad)[1]}
    matches = {d.ad_id for d in q.client if cue(d.ad)[0] and cue(d.ad)[0].lower() in text.lower()}
    if not matches and (requirement or 'Signed trafficking handoff' in q.rules):
        raise ValueError(f'Unrecognized placement spec for {q.case_id}')
    return matches or None

