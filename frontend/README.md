# Fair-Hire frontend

Use Node.js 22.12+ and run these commands from the frontend directory.

```sh
npm ci
npm test
npm run build
npm run dev
```

Vite prints the local URL. The in-memory mock resets on restart. Its student
and recruiter accounts use `student@example.test` and `recruiter@example.test`
with `local-demo-only`. The mock supports account creation, upload, job
publication and recruiter review, with explicitly synthetic assessments.

To use the real API, set `FAIR_HIRE_API_TARGET=http://127.0.0.1:8080` before
starting Vite. Use the credentials configured for the Spring environment.
When running in Compose, the frontend image serves static assets and uses
`FAIR_HIRE_API_UPSTREAM` to proxy `/api` to Spring on the same origin. A local
build expects Spring to be reachable on the chosen upstream URL.

The frontend uses cookie-based sessions. The Spring API determines ownership
and role. See [the browser API contract](API-CONTRACT.md) for the agreed routes.
