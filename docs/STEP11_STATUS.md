## Step 11 - Agent actions (confirmed after your pytest run)
- Internal notes, status changes, reroute (reason required), category/urgency correction, assignment
- Every change writes a TicketEvent; queue/category/urgency overrides also write an AgentCorrection
- Resolving/closing stops the SLA clock; reopening restarts it
- Tests: 43 new in tests/test_ticket_actions.py (expected total 288)
- Limits: no CSRF tokens yet (SameSite=lax cookie only); category change does not move the ticket;
  agents may reroute any ticket (no per-role restriction); replies come in Step 12
