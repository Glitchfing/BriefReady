const API_BASE = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';
// Keep provider and client credentials isolated per browser tab. Both roles may
// be open simultaneously on localhost, where localStorage is otherwise shared.
let sessionRole = sessionStorage.getItem('briefready-active-role') || (new URLSearchParams(window.location.search).has('invite') ? 'client' : 'provider');
export function getToken() {
  return localStorage.getItem('briefready-token-' + sessionRole) || '';
}
export function setSession(token, role, user = null) {
  sessionRole = role;
  sessionStorage.setItem('briefready-active-role', role);
  localStorage.setItem('briefready-token-' + role, token);
  if (user) localStorage.setItem('briefready-user-' + role, JSON.stringify(user));
}
export function clearSession(role = sessionRole) {
  localStorage.removeItem('briefready-token-' + role);
  localStorage.removeItem('briefready-user-' + role);
  if (sessionRole === role) { sessionStorage.removeItem('briefready-active-role'); sessionRole = 'provider'; }
}
export function getSessionRole() { return sessionRole; }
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
  register: (payload) => request('/api/auth/register', { method: 'POST', body: JSON.stringify(payload) }),
  login: (payload) => request('/api/auth/login', { method: 'POST', body: JSON.stringify(payload) }),
  clientRegister: (payload) => request('/api/client/auth/register', { method: 'POST', body: JSON.stringify(payload) }),
  clientLogin: (payload) => request('/api/client/auth/login', { method: 'POST', body: JSON.stringify(payload) }),
  me: () => request('/api/auth/me'),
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
  downloadAttachment: async (id, attachmentId) => {
    const headers = new Headers();
    const token = getToken();
    if (token) headers.set('Authorization', 'Bearer ' + token);
    const response = await fetch(API_BASE + '/api/projects/' + id + '/attachments/' + attachmentId + '/download', { headers });
    if (!response.ok) { const data = await response.json().catch(() => ({})); throw new Error(data.detail || 'Download failed'); }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a'); link.href = url; link.download = 'BriefReady-attachment'; link.click();
    URL.revokeObjectURL(url);
  },
  upload: (id, files) => { const body = new FormData(); files.forEach(file => body.append('files', file)); return request('/api/projects/' + id + '/attachments', { method: 'POST', body }); },
  updateStatus: (id, status) => request('/api/projects/' + id + '/status', { method: 'PATCH', body: JSON.stringify({ status }) })
};
