/**
 * K-94 U-ETDS: rezervasyonda yolcu sayısı kadar yolcu kimliği. Satırlar yolcu sayısına eşitlenir, ilk satır yolcu
 * adından dolar, uyruk TR ise TC kimlik no (algoritma), değilse pasaport no denetlenir; backend hatası ilgili
 * yolcunun alanına bağlanır.
 */
import { act, fireEvent, render, screen } from "@testing-library/react-native";

import PassengerIdentityFields, { usePassengerIdentities } from "@/components/PassengerIdentityFields";
import { ApiError } from "@/lib/api";
import { isValidTc } from "@/lib/passengers";

jest.mock("expo-localization", () => ({ getLocales: () => [{ languageCode: "tr", regionCode: "TR" }] }));

type Ids = ReturnType<typeof usePassengerIdentities>;
let latest: Ids | undefined;
const keep = (v: Ids) => {
  latest = v;
};

function Harness(props: { count: number; country: string; lead: string; sink?: (v: Ids) => void }) {
  const ids = usePassengerIdentities(props.count, props.country, props.lead);
  (props.sink ?? keep)(ids);
  return <PassengerIdentityFields rows={ids.rows} errors={ids.errors} listError={ids.listError} onChange={ids.onChange} />;
}

const ids = () => latest!;

test("TC kimlik no algoritması", () => {
  expect(isValidTc("10000000146")).toBe(true);
  expect(isValidTc("20000000046")).toBe(true);
  expect(isValidTc("12345678901")).toBe(false);
  expect(isValidTc("01234567890")).toBe(false);
  expect(isValidTc("1000000014")).toBe(false);
});

test("yolcu sayısı kadar satır, ilk satır yolcu adından dolar, yasal not görünür", async () => {
  await render(<Harness count={2} country="TR" lead="Ayşe Nur Yılmaz" />);
  expect(screen.getByText("1. yolcu")).toBeTruthy();
  expect(screen.getByText("2. yolcu")).toBeTruthy();
  expect(screen.queryByText("3. yolcu")).toBeNull();
  expect(screen.getByTestId("pax-legal")).toHaveTextContent(
    "Yasal zorunluluk: yolcu bilgileri sefer öncesi Ulaştırma Bakanlığı U-ETDS sistemine bildirilir ve yolculuktan sonra silinir.",
  );
  expect(screen.getByTestId("pax-1-first").props.value).toBe("Ayşe Nur");
  expect(screen.getByTestId("pax-1-last").props.value).toBe("Yılmaz");
  // Uyruk TR: kimlik alanı TC kimlik no.
  expect(screen.getAllByText("T.C. kimlik no")).toHaveLength(2);
  await screen.rerender(<Harness count={3} country="TR" lead="Ayşe Nur Yılmaz" />);
  expect(screen.getByText("3. yolcu")).toBeTruthy();
});

test("yabancı uyrukta kimlik alanı pasaport numarasıdır", async () => {
  await render(<Harness count={1} country="DE" lead="Max Muster" />);
  expect(screen.getByText("Pasaport no")).toBeTruthy();
  expect(screen.queryByText("T.C. kimlik no")).toBeNull();
});

test("eksik ve geçersiz alanlar ilgili yolcunun altında gösterilir, düzeltince kalkar", async () => {
  await render(<Harness count={2} country="TR" lead="Test Yolcu" />);
  await fireEvent.press(screen.getByTestId("pax-1-gender-E"));
  await fireEvent.changeText(screen.getByTestId("pax-1-id"), "1000 0000 146");
  await fireEvent.changeText(screen.getByTestId("pax-2-id"), "12345678901");
  let ok = true;
  await act(async () => {
    ok = ids().validate();
  });
  expect(ok).toBe(false);
  expect(screen.queryByTestId("pax-1-id-error")).toBeNull();
  expect(screen.getByTestId("pax-2-first-error")).toHaveTextContent("Adı yazın.");
  expect(screen.getByTestId("pax-2-gender-error")).toHaveTextContent("Cinsiyeti seçin.");
  expect(screen.getByTestId("pax-2-id-error")).toHaveTextContent("T.C. kimlik numarası geçersiz. 11 haneyi kontrol edin.");
  // Hata ekran okuyucuya alanın ipucu olarak da verilir.
  expect(screen.getByTestId("pax-2-id").props.accessibilityHint).toBe("T.C. kimlik numarası geçersiz. 11 haneyi kontrol edin.");
  await fireEvent.changeText(screen.getByTestId("pax-2-id"), "20000000046");
  expect(screen.queryByTestId("pax-2-id-error")).toBeNull();
  await fireEvent.changeText(screen.getByTestId("pax-2-first"), "Ayşe");
  await fireEvent.changeText(screen.getByTestId("pax-2-last"), "Deneme");
  await fireEvent.press(screen.getByTestId("pax-2-gender-K"));
  expect(screen.getByTestId("pax-2-gender-K").props.accessibilityState).toEqual(expect.objectContaining({ checked: true }));
  await act(async () => {
    ok = ids().validate();
  });
  expect(ok).toBe(true);
  expect(ids().body()).toEqual([
    { first_name: "Test", last_name: "Yolcu", nationality: "TR", gender: "E", id_number: "10000000146" },
    { first_name: "Ayşe", last_name: "Deneme", nationality: "TR", gender: "K", id_number: "20000000046" },
  ]);
});

test("bilgi girilmiş satırın uyruğu müşterinin ülkesi değişince değişmez", async () => {
  await render(<Harness count={2} country="TR" lead="Test Yolcu" />);
  await fireEvent.changeText(screen.getByTestId("pax-1-id"), "10000000146");
  // Müşteri ödeme için ülkeyi (para birimini) değiştirir.
  await screen.rerender(<Harness count={2} country="DE" lead="Test Yolcu" />);
  expect(ids().rows[0].nationality).toBe("TR");
  expect(screen.getAllByText("T.C. kimlik no")).toHaveLength(1);
  // Bilgi girilmemiş satır hâlâ müşterinin ülkesini izler.
  expect(ids().rows[1].nationality).toBe("DE");
  expect(screen.getByText("Pasaport no")).toBeTruthy();
});

test("backend yolcu hatası `position` ile doğru satıra bağlanır", async () => {
  await render(<Harness count={2} country="TR" lead="Test Yolcu" />);
  let handled = false;
  await act(async () => {
    handled = ids().applyApiError(new ApiError(400, "invalid_tc_number", "x", undefined, { position: 2 }));
  });
  expect(handled).toBe(true);
  expect(screen.queryByTestId("pax-1-id-error")).toBeNull();
  expect(screen.getByTestId("pax-2-id-error")).toHaveTextContent("T.C. kimlik numarası geçersiz. 11 haneyi kontrol edin.");
  await act(async () => {
    handled = ids().applyApiError(new ApiError(400, "passenger_list_mismatch", "x", undefined, { expected: 2, given: 1 }));
  });
  expect(screen.getByText("Her yolcu için kimlik bilgilerini girin.")).toBeTruthy();
  // Başka hatalar yolcu hatası sayılmaz.
  expect(ids().applyApiError(new ApiError(400, "price_changed", "x"))).toBe(false);
});
