import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { test } from 'node:test';
import { createMock } from '../src/mock.ts';

test('mock browser contract supports student submission and recruiter review with isolation', async () => {
  const handler = createMock();
  const server = createServer((req, res) => { void handler(req, res, () => { res.statusCode = 404; res.end(); }); });
  await new Promise<void>(resolve => { server.listen(0, '127.0.0.1', resolve); });
  try {
    const address = server.address();
    assert(address && typeof address !== 'string');
    const base = `http://127.0.0.1:${address.port}/api`;
    const csrf = await (await fetch(base + '/auth/csrf')).json();
    const json = (body: object, method = 'POST') => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const send = (path: string, cookie = '', options: RequestInit = {}) => {
      const headers = new Headers(options.headers);
      if (cookie) headers.set('Cookie', cookie);
      if (options.method) headers.set(csrf.headerName, csrf.token);
      return fetch(base + path, { ...options, headers });
    };
    assert.equal((await fetch(base + '/auth/login', json({ email: 'student@example.test', password: 'local-demo-only' }))).status, 403);
    const login = async (email: string, signup = false) => {
      const response = await send('/auth/' + (signup ? 'signup' : 'login'), '', json({ email, password: 'local-demo-only' }));
      assert.equal(response.status, 200);
      const cookie = response.headers.get('Set-Cookie')!;
      assert.match(cookie, /HttpOnly/);
      return cookie.split(';')[0];
    };
    const student = await login('student@example.test');
    const recruiter = await login('recruiter@example.test');
    const other = await login('other@example.test', true);
    const job = (await (await send('/jobs', student)).json())[0];
    const pdf = '%PDF-1.4\nfixture\n';
    const upload = new FormData();
    upload.set('name', 'Synthetic Applicant');
    upload.set('email', 'student@example.test');
    upload.set('resume', new File([pdf], 'fixture.pdf', { type: 'application/pdf' }));
    const response = await send('/jobs/' + job.id + '/applications', student, { method: 'POST', body: upload });
    assert.equal(response.status, 201);
    const item = await response.json();
    const direct = '/applications/' + item.id;
    const review = '/recruiter' + direct;
    assert.equal((await send(direct, other)).status, 404);
    assert.equal((await send(review, student)).status, 403);
    assert.equal(await (await send(review + '/resume', recruiter)).text(), pdf);
    assert.equal((await (await send(direct, student)).json()).proposedOutcome, null);
    const reviewed = await send(review + '/review', recruiter, json({
      outcome: 'ADVANCE',
      reason: 'Verified the concrete contribution.',
      publicFeedback: 'Your tests demonstrated the contribution.',
      corrections: [{
        requirementId: job.requirements[0].id, status: 'SUPPORTED', reason: 'Endpoint tests satisfy the verification criterion.',
        failureType: 'MODEL_ASSESSMENT', spanIds: ['mock-evidence'], trainingApproved: true,
      }],
    }));
    assert.equal(reviewed.status, 200);
    const recruiterDetail = await reviewed.json();
    assert.equal(recruiterDetail.corrections[0].status, 'SUPPORTED');
    const candidate = await (await send(direct, student)).json();
    assert.equal(candidate.finalOutcome, 'ADVANCE');
    assert.equal(candidate.feedback, 'Your tests demonstrated the contribution.');
    assert.equal(candidate.review, undefined);
    assert.equal(candidate.assessments, undefined);
    assert.equal(candidate.qwenAssessments, undefined);
    assert.equal(candidate.corrections, undefined);
    await send('/auth/logout', student, { method: 'POST' });
    assert.equal((await send(direct, student)).status, 401);
  } finally {
    await new Promise<void>(resolve => { server.close(() => resolve()); });
  }
});
