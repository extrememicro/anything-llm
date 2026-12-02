export function canManageWorkspace(user) {
  return !user || ["admin", "manager"].includes(user?.role);
}
