# Fair-Hire

Fair-Hire is an evidence-based résumé review app. Students submit PDFs for published jobs and see their application status and recruiter feedback. Recruiters define job requirements, inspect cited excerpts, and record final decisions. PostgreSQL stores applications, original PDFs, assessments, and feedback.

## Run locally

Install Git and Docker with the Compose v2 plugin. Docker runs the frontend, Spring Boot API, Python analyzer, and PostgreSQL. The default setup uses lexical retrieval and requires no model downloads or API keys.

1. Clone the branch that contains the full stack.

   ```bash
   git clone --branch review/backend https://github.com/n-ithy-a/fair-hire.git
   cd fair-hire
   cp .env.example .env
   ```

2. In `.env`, set `POSTGRES_PASSWORD` and `FAIR_HIRE_DEV_PASSWORD` to different local passwords. Use at least 12 characters for the development password.

3. Build and start the stack.

   ```bash
   docker compose --profile web up --build -d --wait
   ```

4. Open [http://localhost:3000](http://localhost:3000) and sign in with the development password.

   | Account | What to try |
   | --- | --- |
   | `student@example.test` | Apply to a published job with a PDF up to 2 MiB, then check the application status. |
   | `recruiter@example.test` | Open the application, review the evidence, and enter student-visible feedback with the decision. |

   Return to the student’s application to see the published feedback.

If a port is occupied, change `FAIR_HIRE_WEB_PORT` or `FAIR_HIRE_API_PORT` in `.env`. Use `docker compose --profile web ps` to check service health and `docker compose --profile web logs --tail=100` to diagnose startup issues.

To stop the stack and keep your data, run `docker compose --profile web down`. Keep the same PostgreSQL password when reusing the database volume.

## More guides

- [Local development, API, and optional Nomic retrieval](docs/backend.md)
- [Production deployment with TLS, Nomic, and Qwen in shadow mode](docs/production.md)
- [Qwen feedback, training, and model release](training/dpo/README.md)
