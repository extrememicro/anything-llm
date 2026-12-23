const fs = require("fs");
const os = require("os");
const path = require("path");
const storage = fs.mkdtempSync(path.join(os.tmpdir(), "workspace-upload-"));
// Route registration imports pricing, which otherwise refreshes over HTTP.
jest.mock("../../utils/helpers/modelPricing", () => ({}));
process.env.STORAGE_DIR = storage;

jest.mock("../../utils/collectorApi", () => ({ CollectorApi: jest.fn() }));
jest.mock("../../models/telemetry", () => ({
  Telemetry: { sendTelemetry: jest.fn() },
}));
jest.mock("../../models/eventLogs", () => ({
  EventLogs: { logEvent: jest.fn() },
}));

const { workspaceEndpoints } = require("../../endpoints/workspaces");
const { CollectorApi } = require("../../utils/collectorApi");
const { documentsPath } = require("../../utils/files");
const { ROLES } = require("../../utils/middleware/multiUserProtected");

let upload;
workspaceEndpoints(
  new Proxy(
    {},
    {
      get: () => (route, middleware, handler) => {
        if (route === "/workspace/:slug/upload") upload = handler;
      },
    }
  )
);

if (documentsPath !== path.join(storage, "documents"))
  throw new Error("Upload tests require isolated document storage.");
const target = path.join(documentsPath, "Reports");
const collector = {
  online: jest.fn(),
  processDocument: jest.fn(),
  log: jest.fn(),
};

beforeEach(() => {
  jest.clearAllMocks();
  CollectorApi.mockImplementation(() => collector);
  collector.online.mockResolvedValue(true);
  collector.processDocument.mockImplementation(async (filename) => {
    const location = `custom-documents/${filename}.json`;
    fs.mkdirSync(path.join(documentsPath, "custom-documents"), {
      recursive: true,
    });
    fs.writeFileSync(path.join(documentsPath, location), filename);
    return { success: true, documents: [{ location }] };
  });
});

afterEach(() => fs.rmSync(documentsPath, { recursive: true, force: true }));
afterAll(() => fs.rmSync(storage, { recursive: true, force: true }));

async function submit(role, folderName, filename = "report.txt") {
  const file = {
    filename,
    originalname: filename,
    path: path.join(storage, filename),
  };
  fs.writeFileSync(file.path, "staged");
  const response = {
    locals: {
      multiUserMode: role !== null,
      user: role
        ? { role, permissions: role === "uploader" ? ["documents.manage"] : [] }
        : null,
    },
    status: jest.fn().mockReturnThis(),
    json: jest.fn(),
  };
  await upload({ body: { folderName }, file }, response);
  return response;
}

test.each([ROLES.colaborador, "uploader"])(
  "rejects a missing %s destination before processing and clears the staged file",
  async (role) => {
    const response = await submit(role, "Reports");
    expect(response.status).toHaveBeenCalledWith(403);
    expect(response.json).toHaveBeenCalledWith({
      success: false,
      error: "Choose an existing folder or upload files without a folder.",
    });
    expect(collector.online).not.toHaveBeenCalled();
    expect(collector.processDocument).not.toHaveBeenCalled();
    expect(fs.existsSync(path.join(storage, "report.txt"))).toBe(false);
    expect(fs.existsSync(target)).toBe(false);
  }
);

test("keeps loose collaborator uploads in collector storage", async () => {
  const response = await submit(ROLES.colaborador);
  expect(response.status).toHaveBeenCalledWith(200);
  expect(
    fs.existsSync(path.join(documentsPath, "custom-documents/report.txt.json"))
  ).toBe(true);
});

test("accepts each file in a collaborator bulk upload to an existing folder", async () => {
  fs.mkdirSync(target, { recursive: true });
  for (const filename of ["one.txt", "two.txt"]) {
    const response = await submit(ROLES.colaborador, "Reports", filename);
    expect(response.status).toHaveBeenCalledWith(200);
    expect(fs.readFileSync(path.join(target, `${filename}.json`), "utf8")).toBe(
      filename
    );
  }
  expect(fs.readdirSync(target).sort()).toEqual([
    "one.txt.json",
    "two.txt.json",
  ]);
});

test("does not recreate a collaborator destination removed during processing", async () => {
  fs.mkdirSync(target, { recursive: true });
  const process = collector.processDocument.getMockImplementation();
  collector.processDocument.mockImplementationOnce(async (filename) => {
    const result = await process(filename);
    fs.rmdirSync(target);
    return result;
  });
  const response = await submit(ROLES.colaborador, "Reports");
  expect(response.status).toHaveBeenCalledWith(409);
  expect(response.json).toHaveBeenCalledWith({
    success: false,
    error: "Folder unavailable. Check your documents before retrying.",
  });
  expect(fs.existsSync(target)).toBe(false);
  expect(
    fs.existsSync(path.join(documentsPath, "custom-documents/report.txt.json"))
  ).toBe(true);
});

test.each([ROLES.admin, ROLES.manager, null])(
  "%s can create an upload destination (null is single-user)",
  async (role) => {
    const response = await submit(role, "Reports");
    expect(response.status).toHaveBeenCalledWith(200);
    expect(fs.existsSync(path.join(target, "report.txt.json"))).toBe(true);
  }
);
