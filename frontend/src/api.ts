export type Outcome = 'ADVANCE' | 'REVIEW' | 'REJECT' | 'REVIEW_PARSE';
export type Decision = Exclude<Outcome, 'REVIEW_PARSE'>;
export type SupportStatus = 'SUPPORTED' | 'UNCLEAR' | 'NOT_DEMONSTRATED';
export type Judgment = { status: SupportStatus; reason: string; spanIds: string[] };
export type FailureType = 'MODEL_ASSESSMENT' | 'RETRIEVAL' | 'RUBRIC' | 'CONFIRMED';
export type RequirementCorrection = Judgment & { requirementId: string; failureType: FailureType; trainingApproved: boolean };
export type QwenAssessment = {
  requirementId: string;
  judgment: Judgment | null;
  passages: { id: string; quote: string; page: number }[];
  error?: string | null;
};
export type Requirement = { id?: string | null; text: string; classification: 'MANDATORY' | 'PREFERRED'; acceptedEvidence: string; requiredTechnologies?: string[] };
export type Job = { id: string; title: string; description: string; organizationId: string; published: boolean; rubricVersion?: number | null; requirements: Requirement[] };
export type User = { id: string; email: string; role: 'STUDENT' | 'RECRUITER'; organizations: { id: string; name: string }[] };
export type Application = { id: string; jobId: string; applicantName: string; applicantEmail: string; submittedAt: string; rubricVersion: number; processingStatus: string; proposedOutcome?: Outcome | null; finalOutcome?: Outcome | null; feedback?: string | null; timeline?: { status: string; at: string }[] };
export type Assessment = { requirementId: string; text: string; classification: string; supportStatus: string; explanation: string; retrievalScore?: number | null; quote?: string | null; pageNumber?: number | null; startOffset?: number | null; endOffset?: number | null };
export type Detail = Application & {
  assessments?: Assessment[];
  qwenAssessments?: QwenAssessment[];
  corrections?: RequirementCorrection[];
  analysisError?: string | null;
  review?: { reviewerId: string; action: string; outcome: Decision; reason: string; createdAt: string; publicFeedback?: string | null } | null;
};

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export async function request<T>(path: string, options: RequestInit = {}, binary = false): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.method && options.method !== 'GET') {
    const csrf = await request<{ token: string; headerName: string }>('/auth/csrf');
    headers.set(csrf.headerName, csrf.token);
  }
  const response = await fetch('/api' + path, { ...options, credentials: 'same-origin', headers });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new ApiError(response.status, payload.detail || payload.message || `Request failed (${response.status}).`);
  }
  if (response.status === 204) return undefined as T;
  return (binary ? response.blob() : response.json()) as Promise<T>;
}

const json = (method: string, body?: object): RequestInit => ({
  method, ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
});
const id = encodeURIComponent;
export const api = {
  me: () => request<User>('/auth/me'),
  signIn: (email: string, password: string, signup = false) =>
    request<User>(signup ? '/auth/signup' : '/auth/login', json('POST', { email, password })),
  signOut: () => request<void>('/auth/logout', json('POST')),
  jobs: () => request<Job[]>('/jobs'),
  job: (job: string) => request<Job>(`/jobs/${id(job)}`),
  applications: () => request<Application[]>('/applications'),
  application: (app: string) => request<Application>(`/applications/${id(app)}`, { cache: 'no-store' }),
  apply: (job: string, body: FormData) => request<{ id: string }>(`/jobs/${id(job)}/applications`, { method: 'POST', body }),
  recruiterJobs: (org: string) => request<Job[]>(`/recruiter/jobs?organizationId=${id(org)}`),
  draft: (job: string | undefined, body: Pick<Job, 'organizationId' | 'title' | 'description' | 'requirements'>) =>
    request<Job>(`/recruiter/jobs${job ? '/' + id(job) : ''}`, json(job ? 'PUT' : 'POST', body)),
  publish: (job: string) => request<Job>(`/recruiter/jobs/${id(job)}/publish`, json('POST')),
  reviewList: (job: string, outcome: string) => request<Application[]>(`/recruiter/jobs/${id(job)}/applications${outcome ? '?outcome=' + id(outcome) : ''}`),
  reviewDetail: (app: string) => request<Detail>(`/recruiter/applications/${id(app)}`),
  resume: (app: string, recruiter = false) => request<Blob>(`/${recruiter ? 'recruiter/' : ''}applications/${id(app)}/resume`, {}, true),
  decide: (app: string, review: { outcome: Decision; reason: string; publicFeedback?: string; corrections: RequirementCorrection[] }) =>
    request<Detail>(`/recruiter/applications/${id(app)}/review`, json('POST', review)),
};
