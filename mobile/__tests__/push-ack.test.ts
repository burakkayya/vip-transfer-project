// K-102 (#15): gösterilen bildirim sunucuya onaylanır; izin yoksa onaylanmaz (yedek kanal devreye girsin).
type TaskFn = (body: { data?: unknown; error?: unknown }) => Promise<void>;
let task: TaskFn | null = null;

jest.mock("react-native", () => ({ Platform: { OS: "android" } }));
jest.mock("expo-constants", () => ({ __esModule: true, default: { executionEnvironment: "bare", expoConfig: { extra: {} } } }));
jest.mock("expo-task-manager", () => ({ defineTask: (_n: string, fn: TaskFn) => { task = fn; } }));
jest.mock("expo-notifications", () => ({
  registerTaskAsync: jest.fn(async () => null),
  getPermissionsAsync: jest.fn(async () => ({ granted: true })),
}));
jest.mock("@/lib/config", () => ({ VARIANT: "customer" }));
jest.mock("@/lib/api", () => ({ api: jest.fn(async () => undefined), loadSession: jest.fn(async () => true) }));

/* eslint-disable @typescript-eslint/no-require-imports -- taklitler kurulduktan sonra yüklenir */
const Notifications = require("expo-notifications");
const { api, loadSession } = require("@/lib/api");
const { ackUpdates, updateIdOf } = require("@/lib/pushAck");
/* eslint-enable @typescript-eslint/no-require-imports */

const ID = "3f2b8c1e-9a4d-4e6f-8b7a-1c2d3e4f5a6b";

beforeEach(() => {
  api.mockClear();
  loadSession.mockResolvedValue(true);
  Notifications.getPermissionsAsync.mockResolvedValue({ granted: true });
});

test("olay kimliği doğrudan ya da dataString içinden okunur", () => {
  expect(updateIdOf({ data: { update_id: ID }, notification: null })).toBe(ID);
  expect(updateIdOf({ data: { dataString: JSON.stringify({ update_id: ID }) } })).toBe(ID);
  expect(updateIdOf({ data: { dataString: "bozuk" } })).toBeNull();
  expect(updateIdOf(null)).toBeNull();
});

test("arka plan görevi oturumu yükleyip bildirimi onaylar", async () => {
  await task!({ data: { data: { update_id: ID } } });
  expect(loadSession).toHaveBeenCalled();
  expect(api).toHaveBeenCalledWith("me/updates/ack", { body: { ids: [ID] } });
});

test("oturum yoksa, izin yoksa ya da kimlik geçersizse onay gitmez", async () => {
  loadSession.mockResolvedValueOnce(false);
  await task!({ data: { data: { update_id: ID } } });
  await ackUpdates(["../kotu"]);
  Notifications.getPermissionsAsync.mockResolvedValueOnce({ granted: false });
  await ackUpdates([ID]);
  expect(api).not.toHaveBeenCalled();
});
