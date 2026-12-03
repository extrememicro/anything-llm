const { execFileSync } = require("node:child_process");
const { resolve } = require("node:path");

// Load the frontend ES module with Node so this suite can run with the
// repository's CommonJS Jest setup and without installing frontend packages.
function permissionsFor(helper, users) {
  const result = execFileSync(
    process.execPath,
    [
      "--input-type=module",
      "--eval",
      `
        import * as permissions from "./src/utils/workspacePermissions.js";
        const [helper, users] = JSON.parse(process.argv[1]);
        console.log(JSON.stringify(users.map(permissions[helper])));
      `,
      JSON.stringify([helper, users]),
    ],
    { cwd: resolve(__dirname, ".."), encoding: "utf8" }
  );
  return JSON.parse(result);
}

const users = [
  null,
  { role: "admin" },
  { role: "manager" },
  { role: "colaborador" },
  { role: "default" },
];

test("allows single-user, admin and manager workspace management only", () => {
  expect(permissionsFor("canManageWorkspace", users)).toEqual([
    true,
    true,
    true,
    false,
    false,
  ]);
});

test("allows collaborators to manage workspace documents, not default users", () => {
  expect(permissionsFor("canManageWorkspaceDocuments", users)).toEqual([
    true,
    true,
    true,
    true,
    false,
  ]);
});
