import './style.css';
import {
  api, ApiError, type Application, type Decision, type FailureType, type Job, type QwenAssessment,
  type Requirement, type RequirementCorrection, type SupportStatus, type User,
} from './api';

const app = document.querySelector<HTMLElement>('#app')!;
const notice = document.querySelector<HTMLElement>('#notice')!;
let user: User | undefined;
let organization = '';
let renderId = 0;
let feedbackTimer: number | undefined;
const outcomes: Decision[] = ['ADVANCE', 'REVIEW', 'REJECT'];
const supportStatuses: SupportStatus[] = ['SUPPORTED', 'UNCLEAR', 'NOT_DEMONSTRATED'];
const reviewCategories: Record<FailureType, string> = {
  MODEL_ASSESSMENT: 'Model assessment correction',
  RETRIEVAL: 'Missing or irrelevant evidence',
  RUBRIC: 'Rubric issue',
  CONFIRMED: 'Confirmed model assessment',
};
const escape = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]!);
const label = (value: string | null | undefined) => value ? value.toLowerCase().replaceAll('_', ' ').replace(/^./, x => x.toUpperCase()) : '—';
const date = (value: string) => new Date(value).toLocaleString();
const link = (path: string, text: string) => `<a href="#${escape(path)}">${escape(text)}</a>`;
const route = () => window.location.hash.slice(1) || '/';
const go = (path: string) => route() === path ? void show() : (window.location.hash = path);
const role = () => user?.role === 'RECRUITER' ? 'recruiter' : 'student';
const defaultPath = () => user?.role === 'RECRUITER' ? '/recruiter/jobs' : '/jobs';
const text = (data: FormData, field: string) => String(data.get(field) || '').trim();
const blank = (message: string) => `<div class="empty">${escape(message)}</div>`;
const tag = (status?: string | null) => `<span class="status">${escape(label(status))}</span>`;
const formError = '<p class="error" role="alert" hidden></p>';

const shell = (content: string) => `
  <header class="top"><a class="brand" href="#${user ? defaultPath() : '/'}">Fair-Hire</a>
  ${user ? `<nav aria-label="Primary">${link(defaultPath(), 'Jobs')}${user.role === 'STUDENT' ? link('/applications', 'My applications') : ''}</nav>
    <div class="account"><span>${escape(user.email)}</span><button id="logout" class="quiet" type="button">Sign out</button></div>` : ''}
  </header>
  <div class="workspace">${user?.role === 'RECRUITER' && user.organizations.length ? `<aside><label for="organization">Organization</label><select id="organization">${user.organizations.map(item => `<option value="${escape(item.id)}"${organization === item.id ? ' selected' : ''}>${escape(item.name)}</option>`).join('')}</select></aside>` : ''}
  <section class="content">${content}</section></div>`;

function bindShell() {
  document.querySelector('#logout')?.addEventListener('click', async () => {
    try { await api.signOut(); user = undefined; organization = ''; go('/'); }
    catch (error) { notice.textContent = String((error as Error).message); }
  });
  document.querySelector<HTMLSelectElement>('#organization')?.addEventListener('change', event => {
    organization = (event.currentTarget as HTMLSelectElement).value;
    go('/recruiter/jobs');
  });
}

function set(content: string) {
  app.innerHTML = shell(content);
  bindShell();
}

function onForm(id: string, action: (data: FormData, event: SubmitEvent) => Promise<void>) {
  const form = document.querySelector<HTMLFormElement>('#' + id)!;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const buttons = Array.from(form.querySelectorAll<HTMLButtonElement>('button[type=submit]'));
    const errorBox = form.querySelector<HTMLElement>('.error')!;
    errorBox.hidden = true;
    buttons.forEach(button => { button.disabled = true; });
    try { await action(new FormData(form), event); }
    catch (error) {
      errorBox.textContent = (error as Error).message;
      errorBox.hidden = false;
    } finally { buttons.forEach(button => { button.disabled = false; }); }
  });
}

function auth(signup: boolean) {
  set(`<section class="auth card"><h1>${signup ? 'Create a student account' : 'Sign in'}</h1>
    ${import.meta.env.DEV && !user ? '<p>Use your configured local account. In mock mode, use student@example.test or recruiter@example.test with local-demo-only.</p>' : ''}
    <form id="auth"><label>Email<input name="email" type="email" autocomplete="email" required maxlength="254"></label>
    <label>Password<input name="password" type="password" autocomplete="${signup ? 'new-password' : 'current-password'}" required ${signup ? 'minlength="12"' : ''}></label>
    ${formError}<button type="submit">${signup ? 'Create account' : 'Sign in'}</button></form>
    <p>${signup ? link('/', 'Back to sign in') : link('/signup', 'Create a student account')}</p></section>`);
  onForm('auth', async data => {
    await api.signIn(text(data, 'email'), String(data.get('password')), signup);
    try { user = await api.me(); }
    catch (error) {
      if (!signup || !(error instanceof ApiError) || error.status !== 401) throw error;
      notice.textContent = 'Account created. Sign in to continue.';
      go('/');
      return;
    }
    organization = user.organizations[0]?.id || '';
    go(defaultPath());
  });
}

function requirements(values: Requirement[]) {
  return values.length ? `<ul class="requirements">${values.map(item => `<li><div>${tag(item.classification)} <strong>${escape(item.text)}</strong></div><p>${escape(item.acceptedEvidence)}</p>
    ${item.requiredTechnologies?.length ? `<p>Required technologies ${escape(item.requiredTechnologies.join(', '))}</p>` : ''}</li>`).join('')}</ul>` : blank('No requirements are available.');
}

function jobCards(jobs: Job[], recruiter = false) {
  if (!jobs.length) return blank(recruiter ? 'No jobs in this organization.' : 'No published jobs right now.');
  return `<div class="grid">${jobs.map(job => `<article class="card"><h2>${escape(job.title)}</h2>
    <p>${escape(job.description)}</p>
    ${recruiter ? `<p>${tag(job.published ? 'PUBLISHED' : 'DRAFT')}${job.rubricVersion ? ` · Rubric v${escape(job.rubricVersion)}` : ''}</p><div class="actions">${link('/recruiter/jobs/' + job.id + '/edit', 'Edit job')}${link('/recruiter/jobs/' + job.id + '/applications', 'View applications')}</div>` : link('/jobs/' + job.id, 'View job')}</article>`).join('')}</div>`;
}

function applications(rows: Application[], recruiter = false, titles = new Map<string, string>()) {
  if (!rows.length) return blank('No applications to show.');
  return `<div class="table-wrap"><table><thead><tr><th scope="col">${recruiter ? 'Applicant' : 'Job'}</th><th scope="col">Submitted</th><th scope="col">Processing</th>${recruiter ? '<th scope="col">System proposal</th>' : ''}<th scope="col">Final decision</th><th scope="col">Details</th></tr></thead>
    <tbody>${rows.map(row => `<tr><th scope="row">${escape(recruiter ? row.applicantName : titles.get(row.jobId) || row.jobId)}</th><td>${escape(date(row.submittedAt))}</td><td>${tag(row.processingStatus)}</td>${recruiter ? `<td>${tag(row.proposedOutcome)}</td>` : ''}<td>${tag(row.finalOutcome)}</td><td><a href="#${recruiter ? '/recruiter' : ''}/applications/${escape(row.id)}" aria-label="Open application for ${escape(recruiter ? row.applicantName : titles.get(row.jobId) || row.jobId)}">Open</a></td></tr>`).join('')}</tbody></table></div>`;
}

function studentJob(job: Job) {
  set(`<p>${link('/jobs', 'Back to jobs')}</p><h1>${escape(job.title)}</h1><p>${escape(job.description)}</p>
    <h2>Role requirements</h2>${requirements(job.requirements)}
    <section class="card form-card"><h2>Apply for this role</h2><form id="application">
    <label>Full name<input name="name" autocomplete="name" required maxlength="120"></label>
    <label>Email<input name="email" type="email" autocomplete="email" value="${escape(user?.email)}" required maxlength="254"></label>
    <label>Résumé PDF<input name="resume" type="file" accept="application/pdf,.pdf" required></label><p class="hint">PDF only. Maximum size 2 MiB.</p>
    ${formError}<button type="submit">Submit application</button></form></section>`);
  onForm('application', async data => {
    const file = data.get('resume');
    if (!(file instanceof File) || !file.size || !file.name.toLowerCase().endsWith('.pdf') || (file.type && file.type !== 'application/pdf')) throw new Error('Choose a valid PDF.');
    if (file.size > 2 * 1024 * 1024) throw new Error('The PDF must be 2 MiB or smaller.');
    const result = await api.apply(job.id, data);
    notice.textContent = 'Application submitted.';
    go('/applications/' + result.id);
  });
}

function requirementEditor(item?: Requirement) {
  return `<fieldset class="requirement"><legend>Requirement</legend>
    <label>Requirement text<input name="requirement" maxlength="500" required value="${escape(item?.text)}"></label>
    <label>Priority<select name="classification"><option value="MANDATORY">Mandatory</option><option value="PREFERRED"${item?.classification === 'PREFERRED' ? ' selected' : ''}>Preferred</option></select></label>
    <label>Accepted evidence<textarea name="evidence" maxlength="1000" required>${escape(item?.acceptedEvidence)}</textarea></label>
    <label>Required technologies (optional, one per line)<textarea name="technologies" maxlength="809">${escape(item?.requiredTechnologies?.join('\n'))}</textarea></label>
    <button type="button" class="quiet remove">Remove</button></fieldset>`;
}

function editor(job?: Job) {
  set(`<p>${link('/recruiter/jobs', 'Back to jobs')}</p><h1>${job ? 'Edit job draft' : 'Create a job draft'}</h1>
    <form id="job-editor" class="card form-card">
    <label>Job title<input name="title" maxlength="140" required value="${escape(job?.title)}"></label>
    <label>Description<textarea name="description" maxlength="4000" required>${escape(job?.description)}</textarea></label>
    <div id="requirements">${(job?.requirements.length ? job.requirements : [undefined]).map(requirementEditor).join('')}</div>
    <button type="button" class="quiet" id="add-requirement">Add requirement</button>
    ${formError}<div class="actions"><button type="submit" value="draft">Save draft</button><button type="submit" value="publish">Save and publish</button></div></form>`);
  const list = document.querySelector('#requirements')!;
  document.querySelector('#add-requirement')!.addEventListener('click', () => {
    if (list.children.length >= 25) { notice.textContent = 'A job can have up to 25 requirements.'; return; }
    list.insertAdjacentHTML('beforeend', requirementEditor());
    list.lastElementChild?.querySelector('input')?.focus();
  });
  list.addEventListener('click', event => {
    const target = event.target as HTMLElement;
    if (target.classList.contains('remove') && list.children.length > 1) target.closest('fieldset')?.remove();
  });
  onForm('job-editor', async (data, event) => {
    const definitions = data.getAll('requirement').map((value, index) => {
      const requiredTechnologies = String(data.getAll('technologies')[index]).split('\n').map(name => name.trim()).filter(Boolean);
      if (requiredTechnologies.length > 10 || requiredTechnologies.some(name => name.length > 80)) {
        throw new Error('Enter up to ten technologies per requirement, using up to 80 characters per name.');
      }
      return {
        text: String(value).trim(),
        classification: String(data.getAll('classification')[index]) as Requirement['classification'],
        acceptedEvidence: String(data.getAll('evidence')[index]).trim(),
        requiredTechnologies,
      };
    });
    const saved = await api.draft(job?.id, { organizationId: organization, title: text(data, 'title'), description: text(data, 'description'), requirements: definitions });
    job = saved;
    if ((event.submitter as HTMLButtonElement)?.value === 'publish') await api.publish(saved.id);
    notice.textContent = 'Job saved.';
    go('/recruiter/jobs');
  });
}

function download(id: string, recruiter: boolean) {
  document.querySelector('#download')?.addEventListener('click', async () => {
    try {
      const file = await api.resume(id, recruiter);
      const url = URL.createObjectURL(file);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'resume.pdf';
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { notice.textContent = (error as Error).message; }
  });
}

function studentStatus(item: Application) {
  return `<p>Processing ${tag(item.processingStatus)}</p><p>Final decision ${tag(item.finalOutcome)}</p>
    ${item.timeline?.length ? `<h2>Timeline</h2><ol>${item.timeline.map(step => `<li>${escape(label(step.status))} · ${escape(date(step.at))}</li>`).join('')}</ol>` : ''}
    ${item.finalOutcome && item.feedback ? `<h2>Feedback</h2><p class="written-feedback">${escape(item.feedback)}</p>` : ''}`;
}

function refreshStudentStatus(item: Application, active: () => boolean) {
  if (item.finalOutcome) return;
  const section = document.querySelector<HTMLElement>('#student-status')!;
  const visible = studentStatus(item);
  feedbackTimer = window.setTimeout(async () => {
    if (!active()) return;
    let latest = item;
    try {
      if (!document.hidden) latest = await api.application(item.id);
      if (!active()) return;
      const updated = studentStatus(latest);
      if (updated !== visible) section.innerHTML = updated;
    } catch (error) {
      if (!active()) return;
      if (error instanceof ApiError && error.status === 401) {
        user = undefined;
        go('/');
        return;
      }
    }
    refreshStudentStatus(latest, active);
  }, 10000);
}

function qwenEvidence(qwen?: QwenAssessment) {
  if (!qwen) return '';
  const judgment = qwen.judgment;
  return `<details class="qwen-evidence"><summary>Qwen assessment and evidence</summary>
    ${judgment ? `<p>${tag(judgment.status)} ${escape(judgment.reason)}</p>` : ''}
    ${qwen.error ? `<p>${escape(qwen.error)}</p>` : ''}
    ${qwen.passages.map(span => `<blockquote><p>${escape(span.quote)}</p><footer>Page ${escape(span.page)} · Evidence ${escape(span.id)}${judgment?.spanIds.includes(span.id) ? ' · Cited by Qwen' : ''}</footer></blockquote>`).join('')}
    </details>`;
}

function requirementReview(requirementId: string, qwen?: QwenAssessment) {
  const id = escape(requirementId);
  const passages = qwen?.passages ?? [];
  return `<details class="requirement-review"><summary>Review this requirement</summary>
    <label>Reviewed status<select form="decision" name="status-${id}"><option value="">Skip this requirement</option>
      ${supportStatuses.map(status => `<option value="${status}">${label(status)}</option>`).join('')}</select></label>
    <label>Review category<select form="decision" name="category-${id}">
      ${Object.entries(reviewCategories).filter(([value]) => value !== 'CONFIRMED' || qwen?.judgment)
        .map(([value, title]) => `<option value="${value}">${escape(title)}</option>`).join('')}</select></label>
    <label>Assessment reason<textarea form="decision" name="reason-${id}" maxlength="400"></textarea></label>
    ${passages.length ? `<fieldset class="requirement"><legend>Verified evidence</legend>
      ${passages.map(span => `<label class="check"><input type="checkbox" form="decision" name="evidence-${id}" value="${escape(span.id)}">
        <span>Page ${escape(span.page)} · ${escape(span.quote)}</span></label>`).join('')}</fieldset>` : ''}
    ${qwen?.judgment && passages.length ? `<label class="check"><input type="checkbox" form="decision" name="training-${id}">
      <span>Approve this verified model correction for training. Keep identifying information out of the assessment reason.</span></label>` : ''}
    </details>`;
}

function recordedCorrection(correction: RequirementCorrection) {
  return `<section><h4>Recruiter requirement review</h4>
    <p>${tag(correction.status)} ${escape(reviewCategories[correction.failureType])}</p>
    <p class="written-feedback">${escape(correction.reason)}</p>
    ${correction.spanIds.length ? `<p>Verified evidence ${escape(correction.spanIds.join(', '))}</p>` : ''}
    ${correction.trainingApproved ? '<p>Approved for model training.</p>' : ''}</section>`;
}

function collectCorrections(data: FormData, assessments: { requirementId: string; text: string }[],
                            qwenByRequirement: Map<string, QwenAssessment>): RequirementCorrection[] {
  return assessments.flatMap(({ requirementId, text: requirementText }) => {
    const status = text(data, 'status-' + requirementId) as SupportStatus;
    const reason = text(data, 'reason-' + requirementId);
    const spanIds = data.getAll('evidence-' + requirementId).map(String);
    const failureType = text(data, 'category-' + requirementId) as FailureType;
    const trainingApproved = data.has('training-' + requirementId);
    if (!status) {
      if (reason || spanIds.length || trainingApproved) throw new Error(`Select a reviewed status for “${requirementText}”.`);
      return [];
    }
    if (!reason) throw new Error(`Enter an assessment reason for “${requirementText}”.`);
    if (spanIds.length > 4) throw new Error(`Select up to four passages for “${requirementText}”.`);
    if (failureType === 'CONFIRMED' && status !== qwenByRequirement.get(requirementId)?.judgment?.status) {
      throw new Error(`A confirmation for “${requirementText}” must match the Qwen status.`);
    }
    if (trainingApproved && (failureType !== 'MODEL_ASSESSMENT' || (status !== 'UNCLEAR' && !spanIds.length))) {
      throw new Error(`Training approval requires a model assessment correction with evidence for any explicit judgment on “${requirementText}”.`);
    }
    return [{ requirementId, status, reason, spanIds, failureType, trainingApproved }];
  });
}

async function show() {
  const current = ++renderId;
  window.clearTimeout(feedbackTimer);
  notice.textContent = '';
  const path = route().split('?')[0].split('/').filter(Boolean);
  if (!user) return auth(path[0] === 'signup');
  if (!path.length) return go(defaultPath());
  if (path[0] === 'recruiter' && role() !== 'recruiter') return go(defaultPath());
  set('<p role="status">Loading…</p>');
  const active = () => current === renderId;
  try {
    if (path[0] === 'jobs') {
      if (path[1]) {
        const job = await api.job(path[1]);
        if (active()) studentJob(job);
      } else {
        const jobs = await api.jobs();
        if (active()) set(`<h1>Published jobs</h1>${jobCards(jobs)}`);
      }
    } else if (path[0] === 'applications') {
      if (!path[1]) {
        const [rows, jobs] = await Promise.all([api.applications(), api.jobs()]);
        if (active()) set(`<h1>My applications</h1>${applications(rows, false, new Map(jobs.map(job => [job.id, job.title])))}`);
      } else {
        const item = await api.application(path[1]);
        if (!active()) return;
        set(`<p>${link('/applications', 'My applications')}</p><h1>Application status</h1><section class="card">
          <p>Application ID <code>${escape(item.id)}</code></p>
          <div id="student-status" aria-live="polite">${studentStatus(item)}</div>
          <button id="download" class="quiet">Download résumé</button></section>`);
        download(item.id, false);
        refreshStudentStatus(item, active);
      }
    } else if (path[1] === 'jobs') {
      if (!organization) return set(blank('No organization membership is available.'));
      if (path[2] === 'new') return editor();
      if (path[3] === 'applications') {
        const filter = new URLSearchParams(window.location.hash.split('?')[1]).get('outcome') || '';
        const rows = await api.reviewList(path[2], filter);
        if (!active()) return;
        set(`<p>${link('/recruiter/jobs', 'Back to jobs')}</p><h1>Job applications</h1>
          <div class="filter"><label for="outcome-filter">Final decision</label><select id="outcome-filter"><option value="">All outcomes</option>${[...outcomes, 'REVIEW_PARSE'].map(value => `<option value="${value}"${filter === value ? ' selected' : ''}>${label(value)}</option>`).join('')}</select></div>${applications(rows, true)}`);
        document.querySelector('#outcome-filter')!.addEventListener('change', event => go(`/recruiter/jobs/${path[2]}/applications?outcome=${(event.currentTarget as HTMLSelectElement).value}`));
      } else {
        const jobs = await api.recruiterJobs(organization);
        if (!active()) return;
        if (path[3] === 'edit') {
          const job = jobs.find(item => item.id === path[2]);
          if (!job) throw new Error('Job not found in this organization.');
          editor(job);
        } else {
          set(`<div class="section-title"><h1>Organization jobs</h1>${link('/recruiter/jobs/new', 'Create a job')}</div>${jobCards(jobs, true)}`);
        }
      }
    } else if (path[1] === 'applications' && path[2]) {
      const item = await api.reviewDetail(path[2]);
      if (!active()) return;
      const canReview = !item.finalOutcome && !!item.proposedOutcome;
      const qwenByRequirement = new Map(item.qwenAssessments?.map(result => [result.requirementId, result]));
      const correctionByRequirement = new Map(item.corrections?.map(correction => [correction.requirementId, correction]));
      set(`<p>${link('/recruiter/jobs/' + item.jobId + '/applications', 'Back to applications')}</p>
        <h1>${escape(item.applicantName)}</h1><p>${escape(item.applicantEmail)} · Rubric v${escape(item.rubricVersion)}</p>
        <div class="summary"><div>Processing ${tag(item.processingStatus)}</div><div>System proposal ${tag(item.proposedOutcome)}</div><div>Final decision ${tag(item.finalOutcome)}</div></div>
        ${item.review ? `<p class="written-feedback"><strong>Private decision reason</strong> ${escape(item.review.reason)}</p>
          ${item.review.publicFeedback ? `<p class="written-feedback"><strong>Published student feedback</strong> ${escape(item.review.publicFeedback)}</p>` : ''}` : ''}
        <button id="download" class="quiet">Download résumé</button>
        <h2>Requirement assessments</h2>
        ${item.analysisError ? `<p class="error" role="alert">${escape(item.analysisError)}</p>` : ''}
        ${item.assessments?.length ? item.assessments.map(assessment => {
          const qwen = qwenByRequirement.get(assessment.requirementId);
          const correction = correctionByRequirement.get(assessment.requirementId);
          return `<article class="card assessment">
          <h3>${escape(assessment.text || assessment.requirementId)}</h3><p>${tag(assessment.classification)} ${tag(assessment.supportStatus)}</p><p>${escape(assessment.explanation)}</p>
          ${assessment.quote ? `<blockquote>${escape(assessment.quote)}</blockquote><p>Page ${escape(assessment.pageNumber || 'unknown')}${assessment.startOffset != null && assessment.endOffset != null ? ` · Characters ${escape(assessment.startOffset)}–${escape(assessment.endOffset)}` : ''}</p>` : ''}
          ${assessment.retrievalScore == null ? '' : `<p class="hint">Retrieval score ${escape(assessment.retrievalScore)} measures match strength. Verify the quoted evidence before deciding.</p>`}
          ${qwenEvidence(qwen)}
          ${correction ? recordedCorrection(correction) : ''}
          ${canReview ? requirementReview(assessment.requirementId, qwen) : ''}
          </article>`;
        }).join('') : blank('No assessments are available yet. Check again after processing.')}
        ${canReview ? `<form id="decision" class="card form-card"><h2>Record recruiter decision</h2>
          <label for="decision-outcome">Decision</label><select id="decision-outcome" name="outcome" required><option value="">Select an outcome</option>${outcomes.map(value => `<option value="${value}">${label(value)}</option>`).join('')}</select>
          <label>Private decision reason<textarea name="reason" required maxlength="2000"></textarea></label>
          <label>Publish feedback to the student (optional)<textarea name="publicFeedback" maxlength="2000"></textarea></label>${formError}
          <button type="submit">Record decision</button></form>` : ''}`);
      download(item.id, true);
      if (canReview) onForm('decision', async data => {
        await api.decide(item.id, {
          outcome: text(data, 'outcome') as Decision,
          reason: text(data, 'reason'),
          publicFeedback: text(data, 'publicFeedback') || undefined,
          corrections: collectCorrections(data, item.assessments ?? [], qwenByRequirement),
        });
        if (active()) await show();
      });
    } else {
      set(`<h1>Page not found</h1><p>${link(defaultPath(), 'Return to jobs')}</p>`);
    }
  } catch (error) {
    if (!active()) return;
    if (error instanceof ApiError && error.status === 401) { user = undefined; return go('/'); }
    set(`<h1>Unable to load this page</h1><p role="alert">${escape((error as Error).message)}</p><button id="retry">Retry</button>`);
    document.querySelector('#retry')!.addEventListener('click', () => { void show(); });
  }
}

window.addEventListener('hashchange', () => { void show(); });
set('<p role="status">Checking session…</p>');
try { user = await api.me(); organization = user.organizations[0]?.id || ''; }
catch (error) {
  if (!(error instanceof ApiError) || error.status !== 401) notice.textContent = (error as Error).message;
}
await show();
