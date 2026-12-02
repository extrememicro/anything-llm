const { execFileSync } = require("node:child_process");
const { resolve } = require("node:path");

// Load the frontend ES module with Node so this suite can run with the
// repository's CommonJS Jest setup and without installing frontend packages.
function workspaceManagementPermissions(users) {
  const result = execFileSync(
    process.execPath,
    [
      "--input-type=module",
      "--eval",
      `
        import { canManageWorkspace } from "./src/utils/workspacePermissions.js";
        const users = JSON.parse(process.argv[1]);
        console.log(JSON.stringify(users.map(canManageWorkspace)));
      `,
      JSON.stringify(users),
    ],
    { cwd: resolve(__dirname, ".."), encoding: "utf8" }
  );
  return JSON.parse(result);
}

test("allows single-user, admin and manager workspace management only", () => {
  const users = [
    null,
    { role: "admin" },
    { role: "manager" },
    { role: "colaborador" },
    { role: "default" },
  ];
  expect(workspaceManagementPermissions(users)).toEqual([
    true,
    true,
    true,
    false,
    false,
  ]);
});
