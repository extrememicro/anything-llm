// Workspace settings (gear, settings pages, tab switcher): admin/manager only.
export function canManageWorkspace(user) {
  return !user || ["admin", "manager"].includes(user?.role);
}

// Workspace document modal (upload/manage documents): also collaborators,
// matching the PYMING 1.14 behaviour. The server still enforces membership.
export function canManageWorkspaceDocuments(user) {
  return !user || ["admin", "manager", "colaborador"].includes(user?.role);
}
