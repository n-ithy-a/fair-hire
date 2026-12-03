import type { IncomingMessage, ServerResponse } from 'node:http';
import { randomUUID } from 'node:crypto';
import type { Detail, Job, User } from './api.ts';

const org = { id: 'mock-org', name: 'Fair-Hire Studio' };
const recruiter: User = { id: 'mock-recruiter', email: 'recruiter@example.test', role: 'RECRUITER', organizations: [org] };
const demoStudent: User = { id: 'mock-student', email: 'student@example.test', role: 'STUDENT', organizations: [] };
const example: Job = {
  id: 'mock-job', title: 'Backend Engineering Intern', organizationId: org.id, published: true, rubricVersion: 1,
  description: 'Work on a small Java API and test the reliability of its data workflows.',
  requirements: [{ id: 'mock-requirement', text: 'Build and test a backend API', classification: 'MANDATORY', acceptedEvidence: 'A concrete contribution with an implementation detail, test, or outcome.' }],
};
const password = 'local-demo-only';

type MockApplication = { owner: string; detail: Detail; pdf: Buffer };
const candidate = ({ assessments, analysisError, review, proposedOutcome, qwenAssessments, corrections, ...rest }: Detail) => ({ ...rest, proposedOutcome: null });

export function createMock() {
  const users = new Map([recruiter, demoStudent].map(user => [user.email, { user, password }]));
  const sessions = new Map<string, User>();
  const jobs = new Map<string, Job>([[example.id, structuredClone(example)]]);
  const published = new Map<string, Job>([[example.id, structuredClone(example)]]);
  const apps = new Map<string, MockApplication>();
  const csrf = randomUUID();
  const send = (res: ServerResponse, status: number, content?: unknown) => {
    res.writeHead(status, { 'Content-Type': 'application/json' });
    res.end(content === undefined ? undefined : JSON.stringify(content));
  };
  const feedback = (outcome: string) => ({
    ADVANCE: 'Your application has advanced to the next stage.',
    REVIEW: 'The recruiter has requested further review.',
    REJECT: 'Your application was not selected for this role.',
  })[outcome];

  return async (req: IncomingMessage, res: ServerResponse, next: () => void) => {
    const url = new URL(req.url || '/', 'http://localhost');
    if (!url.pathname.startsWith('/api/')) return next();
    const path = url.pathname.slice(4);
    const method = req.method || 'GET';
    const cookie = req.headers.cookie?.match(/(?:^|; )fairhire_mock=([^;]+)/)?.[1] || '';
    const user = sessions.get(cookie);
    const fail = (status: number, detail: string) => send(res, status, { detail });
    const read = async () => {
      const chunks: Buffer[] = [];
      for await (const chunk of req) chunks.push(Buffer.from(chunk));
      return Buffer.concat(chunks);
    };
    const body = async () => JSON.parse((await read()).toString());
    const session = (account: User) => {
      const token = randomUUID();
      sessions.set(token, account);
      res.setHeader('Set-Cookie', `fairhire_mock=${token}; Path=/; HttpOnly; SameSite=Lax`);
      return send(res, 200, account);
    };

    try {
      if (path === '/auth/csrf' && method === 'GET') return send(res, 200, { token: csrf, headerName: 'X-CSRF-TOKEN' });
      if (method !== 'GET' && req.headers['x-csrf-token'] !== csrf) return fail(403, 'Invalid CSRF token.');
      if (path === '/auth/login' && method === 'POST') {
        const input = await body();
        const account = users.get(String(input.email).toLowerCase());
        return account && account.password === input.password ? session(account.user) : fail(401, 'Email or password is incorrect.');
      }
      if (path === '/auth/signup' && method === 'POST') {
        const input = await body();
        const email = String(input.email).toLowerCase();
        if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || typeof input.password !== 'string' || input.password.length < 12) {
          return fail(400, 'Enter a valid email and a password of at least 12 characters.');
        }
        if (users.has(email)) return fail(409, 'An account already exists.');
        const account: User = { id: randomUUID(), email, role: 'STUDENT', organizations: [] };
        users.set(email, { user: account, password: input.password });
        return session(account);
      }
      if (!user) return fail(401, 'Sign in to continue.');
      if (path === '/auth/me' && method === 'GET') return send(res, 200, user);
      if (path === '/auth/logout' && method === 'POST') {
        sessions.delete(cookie);
        res.setHeader('Set-Cookie', 'fairhire_mock=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0');
        return send(res, 204);
      }
      if (path.startsWith('/recruiter/') && user.role !== 'RECRUITER') return fail(403, 'Recruiter access required.');
      if (path === '/jobs' && method === 'GET') return send(res, 200, [...published.values()]);
      if (path === '/applications' && method === 'GET') return send(res, 200, [...apps.values()].filter(app => app.owner === user.id).map(app => candidate(app.detail)));

      const publicJob = path.match(/^\/jobs\/([^/]+)(\/applications)?$/);
      if (publicJob) {
        const job = published.get(publicJob[1]);
        if (!job?.published) return fail(404, 'Published job not found.');
        if (!publicJob[2] && method === 'GET') return send(res, 200, job);
        if (publicJob[2] && method === 'POST') {
          if (user.role !== 'STUDENT') return fail(403, 'Student access required.');
          if ([...apps.values()].some(app => app.owner === user.id && app.detail.jobId === job.id)) return fail(409, 'You have already applied to this job.');
          const bytes = await read();
          const form = await new Request('http://localhost', { method: 'POST', body: new Uint8Array(bytes), headers: { 'Content-Type': req.headers['content-type'] || '' } }).formData();
          const file = form.get('resume');
          const name = String(form.get('name') || '').trim();
          const email = String(form.get('email') || '');
          if (!name || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || !(file instanceof File) || file.type !== 'application/pdf') return fail(400, 'Provide a name, email, and PDF.');
          if (file.size > 2 * 1024 * 1024) return fail(413, 'PDF must be 2 MiB or smaller.');
          const pdf = Buffer.from(await file.arrayBuffer());
          if (pdf.subarray(0, 5).toString() !== '%PDF-') return fail(400, 'The file is not a PDF.');
          const id = randomUUID();
          const at = new Date().toISOString();
          apps.set(id, { owner: user.id, pdf, detail: {
            id, jobId: job.id, applicantName: name, applicantEmail: email,
            rubricVersion: job.rubricVersion || 1, submittedAt: at, processingStatus: 'NEEDS_REVIEW', proposedOutcome: 'REVIEW',
            timeline: ['SUBMITTED', 'PROCESSING', 'NEEDS_REVIEW'].map(status => ({ status, at })),
            assessments: job.requirements.map(item => ({ requirementId: item.id || '', text: item.text, classification: item.classification, supportStatus: 'UNCLEAR', explanation: 'Mock fixture. A recruiter must assess the submitted evidence.' })),
            qwenAssessments: job.requirements.map(item => ({
              requirementId: item.id || '',
              judgment: { status: 'UNCLEAR', reason: 'The mock response did not establish verification.', spanIds: ['mock-evidence'] },
              passages: [{ id: 'mock-evidence', quote: 'Mock fixture: verified a Java API using endpoint tests.', page: 1 }],
            })),
          } });
          return send(res, 201, { id, processingStatus: 'NEEDS_REVIEW' });
        }
      }

      if (path === '/recruiter/jobs') {
        if (method === 'GET') {
          if (url.searchParams.get('organizationId') !== org.id) return fail(404, 'Organization not found.');
          return send(res, 200, [...jobs.values()]);
        }
        if (method === 'POST') {
          const input = await body();
          if (input.organizationId !== org.id) return fail(404, 'Organization not found.');
          const job = { ...input, id: randomUUID(), published: false } as Job;
          jobs.set(job.id, job);
          return send(res, 201, job);
        }
      }

      const recruiterJob = path.match(/^\/recruiter\/jobs\/([^/]+)(?:\/(publish|applications))?$/);
      if (recruiterJob) {
        const job = jobs.get(recruiterJob[1]);
        if (!job || job.organizationId !== org.id) return fail(404, 'Job not found.');
        if (!recruiterJob[2] && method === 'PUT') {
          const input = await body();
          Object.assign(job, { title: input.title, description: input.description, requirements: input.requirements });
          return send(res, 200, job);
        }
        if (recruiterJob[2] === 'publish' && method === 'POST') {
          job.rubricVersion = (job.rubricVersion || 0) + 1;
          job.published = true;
          published.set(job.id, { ...structuredClone(job), requirements: job.requirements.map(item => ({ ...item, id: randomUUID() })) });
          return send(res, 200, job);
        }
        if (recruiterJob[2] === 'applications' && method === 'GET') {
          const outcome = url.searchParams.get('outcome');
          return send(res, 200, [...apps.values()].map(app => app.detail).filter(app => app.jobId === job.id && (!outcome || app.finalOutcome === outcome)));
        }
      }

      const application = path.match(/^\/(recruiter\/)?applications\/([^/]+)(?:\/(resume|review))?$/);
      if (application) {
        const [, recruit, appId, action] = application;
        const app = apps.get(appId);
        if (!app || (recruit ? jobs.get(app.detail.jobId)?.organizationId !== org.id : app.owner !== user.id)) return fail(404, 'Application not found.');
        if (!action && method === 'GET') return send(res, 200, recruit ? app.detail : candidate(app.detail));
        if (action === 'resume' && method === 'GET') {
          res.writeHead(200, { 'Content-Type': 'application/pdf', 'Content-Length': app.pdf.length, 'Cache-Control': 'no-store' });
          return res.end(app.pdf);
        }
        if (recruit && action === 'review' && method === 'POST') {
          const input = await body();
          if (!feedback(input.outcome) || !String(input.reason || '').trim()) return fail(400, 'Select an outcome and enter a reason.');
          if (app.detail.finalOutcome) return fail(409, 'Application already has a final decision.');
          const publicFeedback = typeof input.publicFeedback === 'string' ? input.publicFeedback.trim() : '';
          app.detail.finalOutcome = input.outcome;
          app.detail.review = {
            outcome: input.outcome, reason: input.reason, reviewerId: user.id,
            action: input.outcome === app.detail.proposedOutcome ? 'APPROVE' : 'OVERRIDE',
            createdAt: new Date().toISOString(),
            publicFeedback: publicFeedback || null,
          };
          app.detail.corrections = input.corrections ?? [];
          app.detail.feedback = publicFeedback || feedback(input.outcome);
          app.detail.timeline?.push({ status: 'FINAL_DECISION', at: new Date().toISOString() });
          return send(res, 200, app.detail);
        }
      }
      return fail(404, 'Route not found.');
    } catch {
      return fail(400, 'The request could not be read.');
    }
  };
}
