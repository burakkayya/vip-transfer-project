/** K-99: şoför dönüşünü doldurmaya onay verir; eşleşen iş karttan açılır. */
import { fireEvent, render, waitFor } from "@testing-library/react-native";
import { EmptyLegCard } from "@/components/EmptyLeg";

const mockApi = jest.fn();
const mockPush = jest.fn();
jest.mock("@/lib/api", () => ({ api: (...a: unknown[]) => mockApi(...a) }));
jest.mock("expo-router", () => ({ router: { push: (...a: unknown[]) => mockPush(...a) } }));

const state = (over = {}) => ({ available: true, opted_in: false, share_percent: 50, home_region_id: 7, home_region: "Alanya", matched_leg_id: null, ...over });

beforeEach(() => {
  mockApi.mockReset();
  mockPush.mockReset();
});

test("onay, seçilen ilçeyle gönderilir ve geri alınabilir", async () => {
  mockApi.mockResolvedValueOnce(state());
  const ui = await render(<EmptyLegCard legId="l1" />);
  await waitFor(() => ui.getByText("Dönüşünüzü dolduralım mı?"));
  mockApi.mockResolvedValueOnce([{ id: 7, name: "Alanya" }]);
  await fireEvent.press(ui.getByText("Evet, dönüşümü doldur"));
  await waitFor(() => ui.getByText("Onaylıyorum"));
  mockApi.mockResolvedValueOnce(state({ opted_in: true }));
  await fireEvent.press(ui.getByText("Onaylıyorum"));
  await waitFor(() => ui.getByText("Dönüşünüz için iş aranıyor"));
  expect(mockApi).toHaveBeenLastCalledWith("driver/trips/l1/empty-leg", { body: { home_region_id: 7 } });
  mockApi.mockResolvedValueOnce(state());
  await fireEvent.press(ui.getByText("Onayı geri al"));
  await waitFor(() => expect(mockApi).toHaveBeenLastCalledWith("driver/trips/l1/empty-leg", { method: "DELETE" }));
});

test("eşleşen dönüş işi açılır", async () => {
  mockApi.mockResolvedValueOnce(state({ opted_in: true, matched_leg_id: "l2" }));
  const ui = await render(<EmptyLegCard legId="l1" />);
  await waitFor(() => ui.getByText("Dönüş işiniz hazır"));
  await fireEvent.press(ui.getByText("Dönüş işini aç"));
  expect(mockPush).toHaveBeenCalledWith("/trip/l2");
});

test("uygun olmayan işte kart çizilmez", async () => {
  mockApi.mockResolvedValueOnce(state({ available: false }));
  const ui = await render(<EmptyLegCard legId="l1" />);
  await waitFor(() => expect(mockApi).toHaveBeenCalled());
  expect(ui.queryByText("Dönüşünüzü dolduralım mı?")).toBeNull();
});
