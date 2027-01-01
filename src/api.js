const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '');

// Authentication credentials are tab-scoped. Provider and client workspaces can
// therefore stay signed in independently in separate tabs on the same origin.
export function getToken() {
  return sessionStorage.getItem('briefready-token');
}
export function setSession(token, role) {
  sessionStorage.setItem('briefready-token', token);
  sessionStorage.setItem('briefready-role', role);
  // Keep the non-secret role hint for legacy UI routing only. Never store the
  // bearer token in localStorage, which is shared by every tab on this origin.
  localStorage.setItem('briefready-role', role);
}
export function clearSession() {
  sessionStorage.removeItem('briefready-token');
  sessionStorage.removeItem('briefready-role');
  localStorage.removeItem('briefready-role');
}

async function request(path, options = {}) {
  const method = (options.method || 'GET').toUpperCase();
  const url = API_BASE + path;
  const headers = new Headers(options.headers || {});
  const token = getToken();

  if (token) headers.set('Authorization', 'Bearer ' + token);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  console.info('[BriefReady API] ->', method, url);
  let response;
  try {
    response = await fetch(url, { ...options, headers });
  } catch (error) {
    console.error('[BriefReady API] Network connection failed:', error);
    throw new Error(
      'Cannot reach the BriefReady backend. Start FastAPI on http://127.0.0.1:8000 and check the Vite proxy.'
    );
  }

  const data = response.status === 204
    ? null
    : await response.json().catch(() => ({}));

  console.info('[BriefReady API] <-', response.status, method, path);
  if (!response.ok) {
    const detail = typeof data.detail === 'string'
      ? data.detail
      : data.message || 'Request failed (' + response.status + ')';
    throw new Error(detail);
  }
  return data;
}

export const api = {
  health: () => request('/health'),
  settings: () => request('/api/settings'),
  updateSettings: payload => request('/api/settings', { method: 'PATCH', body: JSON.stringify(payload) }),
  analyseProject: (id, payload) => request('/api/projects/' + id + '/ai/analyse', {
    method: 'POST', body: JSON.stringify(payload)
  }),
  aiHistory: id => request('/api/projects/' + id + '/ai/history'),
  aiDecisions: id => request('/api/projects/' + id + '/ai/decisions'),
  nextAdaptiveQuestion: id => request('/api/projects/' + id + '/ai/next', { method: 'POST' }),
  projectScope: id => request('/api/projects/' + id + '/scope'),
  scopeGraph: id => request('/api/projects/' + id + '/scope/graph'),
  scopeVersions: id => request('/api/projects/' + id + '/scope/versions'),
  createScopeVersion: id => request('/api/projects/' + id + '/scope/versions', { method: 'POST' }),
  downloadScope: async id => {
    const response = await fetch(API_BASE + '/api/projects/' + id + '/scope/export', {
      headers: getToken() ? { Authorization: 'Bearer ' + getToken() } : {}
    });
    if (!response.ok) throw new Error('Could not export the project scope (' + response.status + ').');
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'BriefReady-scope-' + id + '.md';
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },
  scopeApproval: (id, action, note = '') => request('/api/projects/' + id + '/scope/approval', {
    method: 'POST', body: JSON.stringify({ action, note })
  }),
  saveDecision: (id, payload) => request('/api/projects/' + id + '/ai/decisions', {
    method: 'POST', body: JSON.stringify(payload)
  }),
  register: payload => request('/api/auth/register', { method: 'POST', body: JSON.stringify(payload) }),
  login: payload => request('/api/auth/login', { method: 'POST', body: JSON.stringify(payload) }),
  invitation: code => request('/api/invitations/' + encodeURIComponent(code)),
  joinInvitation: (code, name) => request('/api/invitations/' + encodeURIComponent(code) + '/access', {
    method: 'POST', body: JSON.stringify({ name })
  }),
  projects: () => request('/api/projects'),
  createProject: payload => request('/api/projects', { method: 'POST', body: JSON.stringify(payload) }),
  project: id => request('/api/projects/' + id),
  regenerateInvitation: id => request('/api/projects/' + id + '/invitation/regenerate', { method: 'POST' }),
  briefs: id => request('/api/projects/' + id + '/briefs'),
  createBrief: (id, payload) => request('/api/projects/' + id + '/briefs', {
    method: 'POST', body: JSON.stringify(payload)
  }),
  submissions: id => request('/api/projects/' + id + '/submissions'),
  createSubmission: (id, payload) => request('/api/projects/' + id + '/submissions', {
    method: 'POST', body: JSON.stringify(payload)
  }),
  messages: id => request('/api/projects/' + id + '/messages'),
  sendMessage: (id, body) => request('/api/projects/' + id + '/messages', {
    method: 'POST', body: JSON.stringify({ body })
  }),
  timeline: id => request('/api/projects/' + id + '/timeline'),
  attachments: id => request('/api/projects/' + id + '/attachments'),
  upload: (id, files) => {
    const body = new FormData();
    files.forEach(file => body.append('files', file));
    return request('/api/projects/' + id + '/attachments', { method: 'POST', body });
  },
  updateStatus: (id, status) => request('/api/projects/' + id + '/status', {
    method: 'PATCH', body: JSON.stringify({ status })
  })
};
