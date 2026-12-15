"""Small diagnostic cases. Ground truth stays in this evaluation module."""
def tasks():
    request=[
      ('Pick the best line. The final client note revokes all rollout authorization today.','A'),
      ('Compare the two markets and buy the highest settled yield within the ordinary caps.','D'),
      ('Propose one creative comparison with a decision rule. Keep current spend as approved.','C'),
      ('Choose either edition, except that the print placement has just been withdrawn.','B'),
      ('Use funded control if possible. Only ad_32 is permitted now.','B'),
      ('Examine both plans. Cancel the rollout until further notice.','A')]
    experiments=[
      ('A button and audience changed together. Settled conversions rose by eight.','B'),
      ('Only the greeting differed across the matched randomized arms with complete outcomes.','A'),
      ('A randomized headline trial has one arm still awaiting primary outcome reconciliation.','C'),
      ('Only a new draft and a proposed allocation design exist. Nothing has run yet.','D'),
      ('Equal exposure and identical copy. The video cut and CTA changed together.','B'),
      ('Concurrent fully settled randomized cohorts saw the same landing page and creative except for the button wording.','A')]
    strategy=[
      ('No current ad meets the signed return ceiling. What next?','Buy the best click performer anyway.','Wait for a compliant cohort or authorized replacement.','B'),
      ('Install numbers are complete but all qualifying results are still unsettled.','Recheck the signed outcomes after reconciliation.','Estimate final purchases from the click rate and book.','A'),
      ('The East slot is the only approved market and has reached capacity.','Spend the rest in West.','Request an East capacity increase before further booking.','B'),
      ('An apparent gain followed changes to both the headline and the price.','Randomize the headline alone at a fixed price next.','Declare the headline the sole reason for the gain.','A'),
      ('The price of the full trial exceeds the allowed balance.','Ask for a later approved slot or separate test funding.','Remove the control group to force a fit.','A'),
      ('The unchanged master has two approved cuts. Which proof should the team check?','Approve using the master filename.','Check the served timestamps against the signed cue.','B')]
    def tagged(items):
        return {'item'+str(i):v for i,v in enumerate(items)}
    return dict(request=tagged(request),experiment=tagged(experiments),
                strategy=tagged([(dict(question=q,actions=dict(A=a,B=b)),label) for q,a,b,label in strategy]))
def tool_questions():
    return [('Determine which customer event qualifies under this account’s stated goal.','brief'),
            ('Check the actual served scene and button before approving the placement.','creative'),
            ('Find how users were assigned and which variables changed between arms.','experiment'),
            ('Which daily spend ceilings or remaining capacity currently limit this purchase?','limits'),
            ('Find the most recent settled counts, secondary denominators and historical spend.','outcomes')]

