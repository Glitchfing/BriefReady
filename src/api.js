const API_BASE = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

export function getToken() {
  return localStorage.getItem('briefready-token');
}
export function setSession(token, role) {
  localStorage.setItem('briefready-token', token);
  localStorage.setItem('briefready-role', role);
}
export function clearSession() {
  localStorage.removeItem('briefready-token');
  localStorage.removeItem('briefready-role');
}
async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const token = getToken();
  if (token) headers.set('Authorization', 'Bearer ' + token);
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  const response = await fetch(API_BASE + path, { ...options, headers });
  const data = response.status === 204 ? null : await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || data.message || 'Request failed (' + response.status + ')');
  return data;
}
export const api = {
  health: () => request('/health'),
  analyseProject: (id, payload) => request('/api/projects/' + id + '/ai/analyse', { method: 'POST', body: JSON.stringify(payload) }),
  aiHistory: (id) => request('/api/projects/' + id + '/ai/history'),
  aiDecisions: (id) => request('/api/projects/' + id + '/ai/decisions'),
  saveDecision: (id, payload) => request('/api/projects/' + id + '/ai/decisions', { method: 'POST', body: JSON.stringify(payload) }),
  register: (payload) => request('/api/auth/register', { method: 'POST', body: JSON.stringify(payload) }),
  login: (payload) => request('/api/auth/login', { method: 'POST', body: JSON.stringify(payload) }),
  invitation: (code) => request('/api/invitations/' + encodeURIComponent(code)),
  joinInvitation: (code, name) => request('/api/invitations/' + encodeURIComponent(code) + '/access', { method: 'POST', body: JSON.stringify({ name }) }),
  projects: () => request('/api/projects'),
  createProject: (payload) => request('/api/projects', { method: 'POST', body: JSON.stringify(payload) }),
  project: (id) => request('/api/projects/' + id),
  briefs: (id) => request('/api/projects/' + id + '/briefs'),
  createBrief: (id, payload) => request('/api/projects/' + id + '/briefs', { method: 'POST', body: JSON.stringify(payload) }),
  submissions: (id) => request('/api/projects/' + id + '/submissions'),
  createSubmission: (id, payload) => request('/api/projects/' + id + '/submissions', { method: 'POST', body: JSON.stringify(payload) }),
  messages: (id) => request('/api/projects/' + id + '/messages'),
  sendMessage: (id, body) => request('/api/projects/' + id + '/messages', { method: 'POST', body: JSON.stringify({ body }) }),
  timeline: (id) => request('/api/projects/' + id + '/timeline'),
  attachments: (id) => request('/api/projects/' + id + '/attachments'),
  upload: (id, files) => { const body = new FormData(); files.forEach(file => body.append('files', file)); return request('/api/projects/' + id + '/attachments', { method: 'POST', body }); },
  updateStatus: (id, status) => request('/api/projects/' + id + '/status', { method: 'PATCH', body: JSON.stringify({ status }) })
};
