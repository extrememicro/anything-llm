const { execFileSync } = require("node:child_process");
const { resolve } = require("node:path");

// Load the frontend ES modules with Node so this suite can run with the
// repository's CommonJS Jest setup and without installing frontend packages.
function evaluate(expression, input) {
  const result = execFileSync(
    process.execPath,
    [
      "--input-type=module",
      "--eval",
      `
        import * as policy from "./src/utils/workspacePermissions.js";
        import * as registry from "./src/utils/permissions.js";
        const input = JSON.parse(process.argv[1]);
        console.log(JSON.stringify(${expression}));
      `,
      JSON.stringify(input),
    ],
    { cwd: resolve(__dirname, ".."), encoding: "utf8" }
  );
  return JSON.parse(result);
}

const custom = (...permissions) => ({ role: "custom-role", permissions });
const users = {
  singleUser: null,
  admin: { role: "admin" },
  manager: { role: "manager" },
  colaborador: { role: "colaborador", permissions: ["documents.attach"] },
  colaboradorSavedSession: { role: "colaborador" },
  default: { role: "default" },
  customDocuments: custom("documents.manage"),
  customWorkspaces: custom("workspaces.manage"),
  customChatOnly: custom(),
};

function allowed(expression) {
  const names = Object.keys(users);
  const results = evaluate(
    `input.map((user) => ${expression})`,
    Object.values(users)
  );
  return names.filter((_, i) => results[i]);
}

test("opens workspace documents to collaborators and holders of documents.manage", () => {
  expect(allowed("policy.canManageWorkspaceDocuments(user)")).toEqual([
    "singleUser",
    "admin",
    "manager",
    "colaborador",
    "colaboradorSavedSession",
    "customDocuments",
  ]);
});

test("keeps shared folder changes to single-user, admin and manager", () => {
  expect(allowed("policy.canOrganizeSharedFolders(user)")).toEqual([
    "singleUser",
    "admin",
    "manager",
  ]);
});

test("keeps shared file deletion and watching to holders of documents.manage", () => {
  expect(
    allowed("registry.userCan(user, registry.PERMISSIONS.documentsManage)")
  ).toEqual(["singleUser", "admin", "manager", "customDocuments"]);
});

test("gives collaborators chat attachments and no other permission", () => {
  for (const name of ["colaborador", "colaboradorSavedSession"])
    expect(
      evaluate(
        "Object.values(registry.PERMISSIONS).filter((item) => registry.userCan(input, item))",
        users[name]
      )
    ).toEqual(["documents.attach"]);
});

test("lists the collaborator as a role that can be assigned", () => {
  expect(
    evaluate("registry.BUILT_IN_ROLES.map((role) => role.name)", null)
  ).toEqual(["default", "colaborador", "manager", "admin"]);
});

test("offers each user manager only the roles the server lets them give out", () => {
  const assignable = (user) =>
    evaluate(
      `registry.BUILT_IN_ROLES
        .filter((role) => policy.canManageRole(input, role.name, role.permissions))
        .map((role) => role.name)`,
      user
    );
  const managerPermissions = evaluate(
    `registry.permissionsFor({ role: "manager" })`,
    null
  );

  expect(assignable(users.admin)).toEqual([
    "default",
    "colaborador",
    "manager",
    "admin",
  ]);
  expect(assignable(users.manager)).toEqual([
    "default",
    "colaborador",
    "manager",
  ]);
  expect(assignable(custom("users.manage"))).toEqual(["default"]);
  expect(assignable(custom("users.manage", "documents.manage"))).toEqual([
    "default",
    "colaborador",
  ]);
  expect(assignable(custom(...managerPermissions))).toEqual([
    "default",
    "colaborador",
  ]);
  expect(assignable(users.colaborador)).toEqual([]);
});
