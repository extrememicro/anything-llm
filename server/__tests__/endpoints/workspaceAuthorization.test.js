const fs = require("fs");
const path = require("path");
const storage = fs.mkdtempSync(
  path.join(require("os").tmpdir(), "workspace-access-")
);
// Keep model metadata refreshes offline during route registration.
jest.mock("../../utils/helpers/modelPricing", () => ({}));
jest.mock("../../utils/AiProviders/modelMap", () => ({}));
process.env.STORAGE_DIR = storage;
afterAll(() => fs.rmSync(storage, { recursive: true, force: true }));

jest.mock("../../utils/prisma", () => ({
  workspaces: { findFirst: jest.fn(), findMany: jest.fn() },
  workspace_parsed_files: {
    findFirst: jest.fn(),
    deleteMany: jest.fn(),
    aggregate: jest.fn(async () => ({ _sum: { tokenCountEstimate: 0 } })),
  },
}));
jest.mock("../../models/telemetry", () => ({
  Telemetry: { sendTelemetry: jest.fn() },
}));
jest.mock("../../models/eventLogs", () => ({
  EventLogs: { logEvent: jest.fn() },
}));
jest.mock("pkce-challenge", () => ({
  default: async () => ({ code_verifier: "", code_challenge: "" }),
}));
jest.mock("../../utils/files/purgeDocument", () => ({
  purgeDocument: jest.fn(),
}));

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
      get: (_, method) => (path, middleware, handler) => {
        routes.push({
          method,
          path,
          handler,
          middleware: [].concat(middleware),
        });
      },
    }
  );
  registerEndpoints(app);
  return routes;
}

function route(routes, method, path) {
  return routes.find((item) => item.method === method && item.path === path);
}

async function allowed(registered, role, permissions = []) {
  const guards = registered.middleware.filter((item) => item.accessGuard);
  expect(guards.length).toBeGreaterThan(0);
  for (const guard of guards) {
    const next = jest.fn();
    const response = {
      locals: {
        multiUserMode: role !== null,
        user: role ? { role, permissions } : null,
      },
      sendStatus: jest.fn().mockReturnThis(),
      end: jest.fn(),
    };
    await guard({}, response, next);
    if (!next.mock.calls.length) {
      expect(response.sendStatus).toHaveBeenCalledWith(401);
      return false;
    }
  }
  return true;
}

async function expectDocumentAccess(registered) {
  for (const role of [ROLES.admin, ROLES.manager, ROLES.colaborador, null])
    expect(await allowed(registered, role)).toBe(true);
  expect(await allowed(registered, "uploader", ["documents.manage"])).toBe(
    true
  );
  expect(await allowed(registered, ROLES.default)).toBe(false);
  expect(await allowed(registered, "reader")).toBe(false);
}

async function expectPrivilegedOnly(registered) {
  expect(await allowed(registered, ROLES.admin)).toBe(true);
  for (const role of [ROLES.colaborador, ROLES.default, "reader"])
    expect(await allowed(registered, role)).toBe(false);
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

  test("allows assigned-workspace atomic upload and embed", async () => {
    const registered = route(
      routes,
      "post",
      "/workspace/:slug/upload-and-embed"
    );
    await expectDocumentAccess(registered);
    expectMembershipBeforeUpload(registered);
  });

  test("allows user/workspace-scoped parsed-file embedding", async () => {
    const registered = route(
      parsedFilesRoutes,
      "post",
      "/workspace/:slug/embed-parsed-file/:fileId"
    );
    await expectDocumentAccess(registered);
    expect(registered.middleware).toContain(validWorkspaceSlug);
  });

  test("filters workspace listings and parsed embedding by member, workspace and file", async () => {
    const prisma = require("../../utils/prisma");
    const { Workspace } = require("../../models/workspace");
    const { Document } = require("../../models/documents");
    const { directUploadsPath, documentsPath } = require("../../utils/files");
    const workspace = { id: 11, slug: "assigned" };
    const user = { id: 7, role: ROLES.colaborador };
    const membership = { workspace_users: { some: { user_id: 7 } } };
    prisma.workspaces.findMany.mockResolvedValue([workspace]);
    await expect(Workspace.whereWithUser(user)).resolves.toEqual([workspace]);
    expect(prisma.workspaces.findMany).toHaveBeenCalledWith({
      where: membership,
    });
    const request = { params: { slug: "assigned", fileId: "23" } };
    const response = {
      locals: { multiUserMode: true, user },
      status: jest.fn().mockReturnThis(),
      json: jest.fn(),
      send: jest.fn(),
    };
    const parsed = route(
      parsedFilesRoutes,
      "post",
      "/workspace/:slug/embed-parsed-file/:fileId"
    );
    const embed = jest.fn(() => parsed.handler(request, response));
    prisma.workspaces.findFirst
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce(workspace);
    await validWorkspaceSlug(request, response, embed);
    expect(response.status).toHaveBeenCalledWith(404);
    expect(embed).not.toHaveBeenCalled();
    expect(prisma.workspaces.findFirst).toHaveBeenCalledWith(
      expect.objectContaining({ where: { slug: "assigned", ...membership } })
    );

    const location = "report.json";
    expect(directUploadsPath).toBe(path.join(storage, "direct-uploads"));
    expect(documentsPath).toBe(path.join(storage, "documents"));
    fs.mkdirSync(directUploadsPath, { recursive: true });
    fs.writeFileSync(path.join(directUploadsPath, location), "{}");
    const files = prisma.workspace_parsed_files;
    files.findFirst.mockResolvedValue({
      metadata: JSON.stringify({ location }),
    });
    files.deleteMany.mockResolvedValue({ count: 1 });
    const docpath = "custom-documents/report.json";
    const add = jest
      .spyOn(Document, "addDocuments")
      .mockResolvedValue({ embedded: [docpath] });
    const get = jest.spyOn(Document, "get").mockResolvedValue({ docpath });
    await validWorkspaceSlug(request, response, embed);
    await embed.mock.results[0].value;
    const scope = { where: { id: 23, userId: 7, workspaceId: 11 } };
    expect(files.findFirst).toHaveBeenCalledWith(scope);
    expect(files.deleteMany).toHaveBeenCalledWith(scope);
    expect(fs.readFileSync(path.join(documentsPath, docpath), "utf8")).toBe(
      "{}"
    );
    expect(add).toHaveBeenCalledWith(
      expect.objectContaining(workspace),
      [docpath],
      user.id
    );
    expect(response.json).toHaveBeenCalledWith({
      success: true,
      error: null,
      document: { docpath },
    });
    add.mockRestore();
    get.mockRestore();
  });

  test("checks workspace membership before receiving parsed files", () => {
    expectMembershipBeforeUpload(
      route(parsedFilesRoutes, "post", "/workspace/:slug/parse")
    );
  });

  test("keeps moving chat attachments into the global library privileged", async () => {
    await expectPrivilegedOnly(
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
    async (method, path) => {
      const registered = route(routes, method, path);
      expect(registered).toBeDefined();
      await expectDocumentAccess(registered);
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
    "allows collaborator on global document panel route %#",
    async (registerEndpoints, method, path) => {
      const registered = route(
        registeredRoutes(registerEndpoints),
        method,
        path
      );
      expect(registered).toBeDefined();
      await expectDocumentAccess(registered);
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
      test("allows only admin and manager in multi-user mode", async () => {
        expect(
          registered.middleware.find((item) => item.accessGuard).accessGuard
            .roles
        ).toEqual([ROLES.admin, ROLES.manager]);
        for (const role of [ROLES.admin, ROLES.manager, null])
          expect(await allowed(registered, role)).toBe(true);
        for (const role of [ROLES.colaborador, ROLES.default, "uploader"])
          expect(await allowed(registered, role, ["documents.manage"])).toBe(
            false
          );
      });
    }
  );

  test("collaborator cleanup only unembeds from the assigned workspace", async () => {
    const { Workspace } = require("../../models/workspace");
    const { Document } = require("../../models/documents");
    const { purgeDocument } = require("../../utils/files/purgeDocument");
    const workspace = { id: 11, slug: "assigned" };
    const user = { id: 7, role: ROLES.colaborador };
    const get = jest
      .spyOn(Workspace, "getWithUser")
      .mockResolvedValue(workspace);
    const remove = jest
      .spyOn(Document, "removeDocuments")
      .mockResolvedValue(true);
    const response = {
      locals: { multiUserMode: true, user, workspace },
      status: jest.fn().mockReturnThis(),
      end: jest.fn(),
    };
    const documentLocation = "Reports/report.json";
    await route(
      routes,
      "delete",
      "/workspace/:slug/remove-and-unembed"
    ).handler(
      { params: { slug: workspace.slug }, body: { documentLocation } },
      response
    );
    expect(response.status).toHaveBeenCalledWith(200);
    expect(remove).toHaveBeenCalledWith(workspace, [documentLocation], user.id);
    expect(purgeDocument).not.toHaveBeenCalled();
    get.mockRestore();
    remove.mockRestore();
  });

  test.each([
    ["post", "/workspace/new"],
    ["post", "/workspace/:slug/update"],
    ["delete", "/workspace/:slug"],
    ["delete", "/workspace/:slug/reset-vector-db"],
    ["post", "/workspace/:slug/suggested-messages"],
    ["get", "/workspace/:slug/prompt-history"],
    ["delete", "/workspace/:slug/prompt-history"],
    ["delete", "/workspace/:slug/prompt-history/:id"],
  ])(
    "denies collaborator from privileged operation %s %s",
    async (method, path) => {
      await expectPrivilegedOnly(route(routes, method, path));
    }
  );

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
    "denies collaborator from global route %#",
    async (registerEndpoints, method, path) => {
      const registered = route(
        registeredRoutes(registerEndpoints),
        method,
        path
      );
      expect(registered).toBeDefined();
      await expectPrivilegedOnly(registered);
    }
  );
});
