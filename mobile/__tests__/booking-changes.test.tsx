/** K-103: ek ödeme kartı ve şoförün kişi sayısı bildirimi. */
import { act, fireEvent, render, screen } from "@testing-library/react-native";
import * as WebBrowser from "expo-web-browser";

import ChargeCards from "@/components/ChargeCard";
import { PassengerCountCard } from "@/components/PassengerCount";
import { api } from "@/lib/api";
import type { Booking, BookingCharge, Trip } from "@/lib/types";

jest.mock("expo-localization", () => ({ getLocales: () => [{ languageCode: "tr", regionCode: "TR" }] }));
jest.mock("expo-web-browser", () => ({ openBrowserAsync: jest.fn().mockResolvedValue({ type: "dismiss" }) }));
jest.mock("@/lib/config", () => ({ ...jest.requireActual("@/lib/config"), paymentPageUrl: (u: string) => u }));
jest.mock("@/lib/api", () => ({ ...jest.requireActual("@/lib/api"), api: jest.fn() }));

const mockedApi = api as jest.MockedFunction<typeof api>;

const charge = (over: Partial<BookingCharge> = {}): BookingCharge => ({
  id: "c1", booking_leg_id: "l1", kind: "daily_overage", status: "odeme_bekliyor", amount: "45.00", currency: "EUR",
  extra_hours: 2, extra_km: 30, payable: true, ...over,
});
const booking = (charges: BookingCharge[]) => ({ booking_code: "GATEST01", charges }) as Booking;

beforeEach(() => {
  mockedApi.mockReset();
  (WebBrowser.openBrowserAsync as jest.Mock).mockClear();
});

test("ek ödeme kendi ödeme sayfasını açar ve rezervasyonu yeniler", async () => {
  mockedApi.mockResolvedValue({ iframe_url: "https://www.paytr.com/odeme/guvenli/x" });
  const refresh = jest.fn().mockResolvedValue(null);
  await render(<ChargeCards booking={booking([charge()])} onRefresh={refresh} />);
  expect(screen.getByText("Paketi aşan kullanım: 2 saat, 30 km.")).toBeTruthy();
  await act(async () => {
    fireEvent.press(screen.getByText("Kartla öde"));
  });
  expect(mockedApi).toHaveBeenCalledWith("me/bookings/GATEST01/charges/c1/payments", { body: {} });
  expect(WebBrowser.openBrowserAsync).toHaveBeenCalledWith("https://www.paytr.com/odeme/guvenli/x");
  expect(refresh).toHaveBeenCalled();
});

test("ödenmiş ek ödemede düğme yoktur", async () => {
  await render(<ChargeCards booking={booking([charge({ status: "odendi", payable: false })])} onRefresh={jest.fn()} />);
  expect(screen.getByText("Ödendi")).toBeTruthy();
  expect(screen.queryByText("Kartla öde")).toBeNull();
});

test("şoför yalnızca kişi sayısını bildirir; sığmazsa beklemesi söylenir", async () => {
  mockedApi.mockResolvedValue({ fits: false });
  const done = jest.fn();
  await render(<PassengerCountCard trip={{ leg_id: "l1", passenger_count: 2 } as Trip} onDone={done} />);
  await act(async () => {
    fireEvent.press(screen.getByText("Daha fazla yolcu geldi"));
  });
  await act(async () => {
    fireEvent.press(screen.getByLabelText("Artır"));
  });
  await act(async () => {
    fireEvent.press(screen.getByText("Kişi sayısını bildir"));
  });
  expect(mockedApi).toHaveBeenCalledWith("driver/trips/l1/passenger-count", { body: { count: 4 } });
  expect(screen.getByText(/araca sığmıyor/)).toBeTruthy();
  expect(done).not.toHaveBeenCalled();
});
