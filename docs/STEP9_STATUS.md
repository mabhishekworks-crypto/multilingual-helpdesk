## Step 9 - Staff login and roles
- bcrypt password hashes (min 8 chars, max 72 bytes), signed session cookie holding only the user id
- /login, POST /logout, safe `next` redirect (same-site paths only), generic error for bad logins
- Queue pages now require login; /admin/users is admin-only (agents get 403); anonymous users are redirected to /login
- Sidebar shows queue names/counts only to signed-in staff; the public form and /api/tickets/import stay public
- App refuses to start outside development with the placeholder SECRET_KEY
- Demo accounts (DEVELOPMENT ONLY, change them): `python -m scripts.create_demo_users`
    admin@example.com / Admin#dev2026      agent@example.com / Agent#dev2026
  Override with DEMO_ADMIN_PASSWORD / DEMO_AGENT_PASSWORD. Real accounts: `python -m scripts.create_user`
- Limits: no CSRF tokens (SameSite=Lax cookie only), no login rate limiting (Day 4), the import API is unauthenticated
- Status: written without FastAPI installed in the sandbox; syntax-checked only. Confirm with pytest.
