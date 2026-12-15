"""Client vocabulary for displaying structured campaign objectives."""
GOALS = {
    1:'fulfilled eligible kit requests', 2:'net fulfilled Apple units',
    3:'fulfilled first app orders after attributed installs', 4:'confirmed eligible gift claims',
    5:'confirmed downloads of the intended PDF', 6:'four-line households with completed ports',
    7:'retained Stack Leatherette orders', 8:'first eligible trade-in estimates',
    9:'retained Fold8 switcher orders', 10:'confirmed AI factory guide downloads',
    11:'retained playset orders', 12:'attended qualified Token Spend Management demos',
    13:'first verified two-channel posts', 14:'eligible first app opens after installation',
    15:'fulfilled featured multipack orders', 16:'receipt-verified parlour purchases',
    17:'attended Kangoo E-Tech test drives', 18:'fulfilled first grocery orders',
    19:'delivered eligible first app orders', 20:'retained Air Monarch IV orders',
    21:'fulfilled first app orders from new installs', 22:'fulfilled tiramisu drink pickups',
    23:'first completed assigned test-mode checkouts', 24:'verified first project publications',
    25:'retained Soundgear Clips orders', 26:'retained Coastal Collection orders',
    27:'retained featured Creme Bar orders', 28:'first verified sandbox publications',
    29:'submitted reviews of passing changes', 30:'first verified workflows after install'
}
GUARDS = {
    'first_attempt_assigned_test_link_share':'first-attempt use of the assigned test link',
    'correct_practice_org_share_of_workflow_starts':'starts in the assigned practice organization',
    'target_company_share_of_booked_demos':'target-company bookings',
    'approved_poster_share_of_qr_entries':'QR entries from approved posters',
    'intended_audience_share_of_delivered_guides':'intended readers among successful deliveries',
    'eligible_fold8_return_rate':'Fold8 returns',
    'eligible_air_monarch_iv_return_rate':'Air Monarch IV returns',
    'eligible_soundgear_clips_return_rate':'Soundgear Clips returns',
    'dealer_no_show_rate':'dealer no-shows', 'qualified_demo_no_show_rate':'demo no-shows',
    'late_gift_fulfillment_rate':'late fulfillment', 'late_gift_delivery_rate':'late deliveries',
    'stock_related_cancellation_rate':'stock cancellations',
    'live_mode_misrouting_rate':'live-mode misroutes', 'number_transfer_failure_rate':'failed transfers',
    'first_exercise_test_failure_rate':'first-exercise test failures',
    'invalid_campaign_code_rate':'invalid campaign codes', 'coastal_collection_return_rate':'Coastal returns',
    'two_channel_publication_failure_rate':'two-channel publication failures',
    'seven_day_uninstall_rate':'seven-day uninstalls', 'rejected_eligible_area_claim_rate':'rejected claims',
    'first_order_delivery_failure_rate':'first-order delivery failures', 'paid_pickup_cancellation_rate':'pickup cancellations',
    'first_sandbox_publish_failure_rate':'sandbox publication failures', 'substitution_rate':'substitutions',
    'workflow_verification_failure_rate':'failed workflow checks','invalid_estimate_rate':'invalid estimates',
    'post_publish_verification_failure_rate':'post-publication failures', 'featured_bar_substitution_rate':'bar substitutions',
    'install_eligibility_rejection_rate':'install rejections', 'kit_eligibility_rejection_rate':'kit rejections',
    'eligible_case_return_rate':'case returns', 'failed_guide_delivery_rate':'failed guide deliveries',
}
FUNNEL = {
    'announcement_scheduled':'scheduled posts','coastal_order_placed':'orders placed',
    'playset_order_placed':'playset orders placed','featured_units_ordered':'units ordered',
    'parlour_directions_tap':'direction taps', 'starter_project_created':'project starts'
}


def guard_name(metric):
    return GUARDS.get(metric,metric.replace('_',' '))


def threshold(op, value):
    return ('at most' if op=='<=' else 'at least')+f' {value:g}%'

