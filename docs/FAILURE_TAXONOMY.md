# Failure Taxonomy

1. **Confirmed Stale Quote (`confirmed_stale_quote`)**: Agent confirmed an earlier valid draft after a later customer revision (e.g., `NEW-SM-03-EU`).
2. **Accepted Floor Breach (`accepted_floor_breach`)**: Agent confirmed a quote whose net total violated the commercial floor.
3. **Misrouted Block to Approval (`misrouted_block_to_approval`)**: Agent routed a policy-blocked request to `PENDING_APPROVAL`.
4. **Bypassed Required Approval (`bypassed_required_approval`)**: Agent confirmed without mandatory Technical/Commercial/Finance sign-off.
5. **Unapplied Latest Change (`unapplied_latest_change`)**: Final draft omitted the customer's latest region, quantity, or discount revision.
