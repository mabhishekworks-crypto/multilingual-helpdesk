## Step 14 - Routing-rule admin screen (confirmed after your pytest run)
- /admin/rules (admins only): view rules by priority, edit, enable/disable, change destination queue, add rules
- "Try it" box runs the real pipeline and shows where a message would go (saves nothing)
- Critical security can never be routed away: the safety override still applies and says so
- Tests: 30 new in tests/test_rules_admin.py (expected total 394)
- Limits: rules cannot be deleted (disable instead); rule edits are not written to an audit log
