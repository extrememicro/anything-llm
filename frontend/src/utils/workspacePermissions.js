import {
  PERMISSIONS,
  canGrant,
  isAdmin,
  permissionsFor,
  userCan,
} from "./permissions.js";

// PYMING document policy on top of the upstream permissions.
// The server enforces every rule here, including workspace membership.

/**
 * The PYMING collaborator role. It does not hold `documents.manage`, which is
 * instance-wide: it only gets document access in its assigned workspaces.
 * @param {{role?: string}|null} user
 * @returns {boolean}
 */
export function isCollaborator(user) {
  return user?.role === "colaborador";
}

/**
 * Whether the user may open the workspace document modal and embed files into
 * a workspace. With no user the app is in single-user mode.
 * @param {{role?: string, permissions?: string[]}|null} user
 * @returns {boolean}
 */
export function canManageWorkspaceDocuments(user) {
  return isCollaborator(user) || userCan(user, PERMISSIONS.documentsManage);
}

/**
 * Whether the user may create shared document folders and move files between
 * them. In multi-user mode this is for the built-in admin and manager roles
 * only: a custom role does not get it, even with `documents.manage`.
 * @param {{role?: string}|null} user
 * @returns {boolean}
 */
export function canOrganizeSharedFolders(user) {
  return !user || ["admin", "manager"].includes(user.role);
}

/**
 * Whether the user may give out a role, or change a user who holds it. Mirrors
 * `canManageRole` and `canGrant` in server/utils/helpers/admin. The built-in
 * manager and collaborator roles allow more than their permission lists say:
 * only a manager may handle managers, and handling collaborators also takes
 * `documents.manage`.
 * @param {{role?: string, permissions?: string[]}|null} currentUser
 * @param {string} role - The role's name.
 * @param {string[]} permissions - What the role holds.
 * @returns {boolean}
 */
export function canManageRole(currentUser, role, permissions) {
  if (isAdmin(currentUser)) return true;
  if (!userCan(currentUser, PERMISSIONS.usersManage)) return false;
  if (role === "admin") return false;
  if (role === "manager" && currentUser.role !== "manager") return false;
  if (
    role === "colaborador" &&
    !userCan(currentUser, PERMISSIONS.documentsManage)
  )
    return false;
  return canGrant(permissionsFor(currentUser), permissions);
}
