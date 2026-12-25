/** K-97: buluşma noktası kartı ve karşılama tabelası. */
import { fireEvent, render, waitFor } from "@testing-library/react-native";
import NameSign from "@/components/NameSign";
import { MeetingGuideCard } from "@/components/MeetingTools";
import { t } from "@/lib/i18n";
import type { BookingLeg } from "@/lib/types";

const mockApi = jest.fn();
jest.mock("@/lib/api", () => ({ api: (...a: unknown[]) => mockApi(...a), accessToken: () => null }));
jest.mock("@/components/MapCanvas", () => ({ __esModule: true, default: () => null }));
jest.mock("expo-web-browser", () => ({ openBrowserAsync: jest.fn() }));

const guide = (point: unknown) => ({ airport: "Antalya Havalimanı", airport_iata: "AYT", guides: [{ id: 1, terminal: "", steps: [], point }] });
const leg = (over = {}) => ({
  id: "l1", status: "yolda", pickup_at: new Date(Date.now() + 3600_000).toISOString(), pickup_region: { type: "havalimani" },
  passenger_status: "cikiyor", driver: { first_name: "Ali" }, flight: null, ...over,
}) as unknown as BookingLeg;

beforeEach(() => mockApi.mockReset());

test("onaylı nokta gösterilir ve tek dokunuşla sürücüye bildirilir", async () => {
  mockApi.mockResolvedValueOnce(guide({ lat: "36.9", lng: "30.8", label: "Çıkış kapısının önü" }));
  const onStatus = jest.fn();
  // Yolcu durum bildirdiği için kart kendiliğinden açılır.
  const ui = await render(<MeetingGuideCard code="GT1" leg={leg()} driver={null} onStatus={onStatus} />);
  await waitFor(() => ui.getByText("Çıkış kapısının önü"));
  mockApi.mockResolvedValueOnce({ passenger_status: "noktada" });
  await fireEvent.press(ui.getByText(t("meet.pointHere")));
  await waitFor(() => expect(onStatus).toHaveBeenCalledWith("noktada"));
  expect(mockApi).toHaveBeenLastCalledWith("me/bookings/GT1/passenger-status", { body: { status: "noktada" } });
});

test("onaysız noktada düğme ve harita bağlantısı yoktur", async () => {
  mockApi.mockResolvedValueOnce(guide(null));
  const ui = await render(<MeetingGuideCard code="GT1" leg={leg()} driver={null} onStatus={jest.fn()} />);
  await waitFor(() => expect(mockApi).toHaveBeenCalled());
  expect(ui.queryByText(t("meet.pointHere"))).toBeNull();
  expect(ui.queryByText(t("meet.pointWalk"))).toBeNull();
});

test("tabela yolcu adını ve kodun son dört hanesini gösterir", async () => {
  const ui = await render(<NameSign visible onClose={jest.fn()} name="Anna Smith" code="GTW-7K2M9X" flight="TK2414" />);
  ui.getByText("ANNA SMITH");
  ui.getByText("2M9X");
});
