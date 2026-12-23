process.env.STORAGE_DIR = require("path").resolve(__dirname, "../../storage");

const { adminEndpoints } = require("../../endpoints/admin");
const { documentEndpoints } = require("../../endpoints/document");
const { liveSyncEndpoints } = require("../../endpoints/experimental/liveSync");
const { systemEndpoints } = require("../../endpoints/system");
const { workspaceEndpoints } = require("../../endpoints/workspaces");
const {
  workspaceParsedFilesEndpoints,
} = require("../../endpoints/workspacesParsedFiles");
const { handleFileUpload } = require("../../utils/files/multer");
const { ROLES } = require("../../utils/middleware/multiUserProtected");
const { validWorkspaceSlug } = require("../../utils/middleware/validWorkspace");

function registeredRoutes(registerEndpoints) {
  const routes = [];
  const app = new Proxy(
    {},
    {
      get: (_, method) => (path, middleware) => {
        routes.push({ method, path, middleware: [].concat(middleware) });
      },
    }
  );
  registerEndpoints(app);
  return routes;
}

function route(routes, method, path) {
  return routes.find((item) => item.method === method && item.path === path);
}

function rolesFor(route) {
  return route.middleware.find((middleware) => middleware.allowedRoles)
    ?.allowedRoles;
}

function expectPrivilegedOnly(route) {
  const roles = rolesFor(route);
  expect(roles).toBeDefined();
  expect(roles.length).toBeGreaterThan(0);
  expect(
    roles.every((role) => [ROLES.admin, ROLES.manager].includes(role))
  ).toBe(true);
}

function expectMembershipBeforeUpload(registered) {
  expect(registered.middleware).toContain(validWorkspaceSlug);
  expect(registered.middleware.indexOf(validWorkspaceSlug)).toBeLessThan(
    registered.middleware.indexOf(handleFileUpload)
  );
}

describe("collaborator workspace route authorization", () => {
  const routes = registeredRoutes(workspaceEndpoints);
  const parsedFilesRoutes = registeredRoutes(workspaceParsedFilesEndpoints);

  test("allows assigned-workspace atomic upload and embed", () => {
    const registered = route(
      routes,
      "post",
      "/workspace/:slug/upload-and-embed"
    );
    expect(rolesFor(registered)).toContain(ROLES.colaborador);
    expectMembershipBeforeUpload(registered);
  });

  test("allows user/workspace-scoped parsed-file embedding", () => {
    const registered = route(
      parsedFilesRoutes,
      "post",
      "/workspace/:slug/embed-parsed-file/:fileId"
    );
    expect(rolesFor(registered)).toContain(ROLES.colaborador);
    expect(registered.middleware).toContain(validWorkspaceSlug);
  });

  test("checks workspace membership before receiving parsed files", () => {
    expectMembershipBeforeUpload(
      route(parsedFilesRoutes, "post", "/workspace/:slug/parse")
    );
  });

  test("keeps moving chat attachments into the global library privileged", () => {
    expectPrivilegedOnly(
      route(parsedFilesRoutes, "post", "/workspace/:slug/move-parsed-files")
    );
  });

  test.each([
    ["post", "/workspace/:slug/upload"],
    ["post", "/workspace/:slug/upload-link"],
    ["post", "/workspace/:slug/update-embeddings"],
    ["post", "/workspace/:slug/update-pin"],
    ["delete", "/workspace/:slug/remove-and-unembed"],
    ["get", "/workspace/:slug/embed-progress"],
    ["delete", "/workspace/:slug/embed-queue"],
  ])(
    "allows collaborator document management on assigned workspace %s %s",
    (method, path) => {
      const registered = route(routes, method, path);
      expect(registered).toBeDefined();
      expect(rolesFor(registered)).toEqual(
        expect.arrayContaining([ROLES.admin, ROLES.manager, ROLES.colaborador])
      );
      expect(registered.middleware).toContain(validWorkspaceSlug);
      if (registered.middleware.includes(handleFileUpload))
        expectMembershipBeforeUpload(registered);
    }
  );

  test.each([
    [systemEndpoints, "get", "/system/local-files"],
    [systemEndpoints, "get", "/system/local-files/search"],
    [systemEndpoints, "post", "/system/local-files/by-docpaths"],
  ])(
    "allows collaborator on global document panel route %s %s",
    (registerEndpoints, method, path) => {
      const registered = route(
        registeredRoutes(registerEndpoints),
        method,
        path
      );
      expect(registered).toBeDefined();
      expect(rolesFor(registered)).toEqual(
        expect.arrayContaining([ROLES.admin, ROLES.manager, ROLES.colaborador])
      );
    }
  );

  describe.each(["/document/create-folder", "/document/move-files"])(
    "shared document organization POST %s",
    (path) => {
      const registered = route(
        registeredRoutes(documentEndpoints),
        "post",
        path
      );
      const guard = registered.middleware.find((item) => item.allowedRoles);

      test("allows exactly admin and manager in multi-user mode", () => {
        expect(rolesFor(registered)).toEqual([ROLES.admin, ROLES.manager]);
      });

      test.each([
        [ROLES.admin, true],
        [ROLES.manager, true],
        [ROLES.colaborador, false],
        [ROLES.default, false],
        [null, true],
      ])(
        "applies the role policy for %s (null is single-user)",
        async (role, allowed) => {
          const next = jest.fn();
          const response = {
            locals: {
              multiUserMode: role !== null,
              user: role ? { role } : null,
            },
            sendStatus: jest.fn().mockReturnThis(),
            end: jest.fn(),
          };
          await guard({}, response, next);
          if (allowed) {
            expect(next).toHaveBeenCalledTimes(1);
            expect(response.sendStatus).not.toHaveBeenCalled();
          } else {
            expect(next).not.toHaveBeenCalled();
            expect(response.sendStatus).toHaveBeenCalledWith(401);
          }
        }
      );
    }
  );

  test.each([
    ["post", "/workspace/new"],
    ["post", "/workspace/:slug/update"],
    ["delete", "/workspace/:slug"],
    ["delete", "/workspace/:slug/reset-vector-db"],
    ["post", "/workspace/:slug/suggested-messages"],
    ["get", "/workspace/:slug/prompt-history"],
    ["delete", "/workspace/:slug/prompt-history"],
    ["delete", "/workspace/:slug/prompt-history/:id"],
  ])("denies collaborator from privileged operation %s %s", (method, path) => {
    expectPrivilegedOnly(route(routes, method, path));
  });

  test.each([
    [systemEndpoints, "delete", "/system/remove-document"],
    [systemEndpoints, "delete", "/system/remove-documents"],
    [systemEndpoints, "delete", "/system/remove-folder"],
    [systemEndpoints, "post", "/system/upload-logo"],
    [systemEndpoints, "get", "/system/remove-logo"],
    [systemEndpoints, "post", "/system/update-env"],
    [liveSyncEndpoints, "post", "/experimental/toggle-live-sync"],
    [liveSyncEndpoints, "get", "/experimental/live-sync/queues"],
    [liveSyncEndpoints, "post", "/workspace/:slug/update-watch-status"],
    [adminEndpoints, "get", "/admin/system-preferences-for"],
    [adminEndpoints, "post", "/admin/system-preferences"],
  ])(
    "denies collaborator from global route %s %s",
    (registerEndpoints, method, path) => {
      const registered = route(
        registeredRoutes(registerEndpoints),
        method,
        path
      );
      expect(registered).toBeDefined();
      expectPrivilegedOnly(registered);
    }
  );
});
