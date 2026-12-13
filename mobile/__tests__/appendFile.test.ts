import { appendFile } from "@/lib/api";

// Dosya parçası: telefonda React Native biçimi ({ uri, name, type }), web'de seçicinin döndürdüğü gerçek File
// (web önizlemesinde nesne metne dönüşüp sunucu 422 veriyordu; 2026-12-13).
function fakeForm() {
  const append = jest.fn();
  return { form: { append } as unknown as FormData, append };
}

test("telefonda uri ve tür React Native biçiminde eklenir", () => {
  const { form, append } = fakeForm();
  appendFile(form, "file", { uri: "file:///cache/ehliyet.png", name: "ehliyet.png", mimeType: null });
  expect(append).toHaveBeenCalledWith("file", { uri: "file:///cache/ehliyet.png", name: "ehliyet.png", type: "image/png" });
});

test("web'de seçicinin File nesnesi dosya adıyla doğrudan eklenir", () => {
  const { form, append } = fakeForm();
  const file = new Blob(["%PDF"], { type: "application/pdf" });
  appendFile(form, "file", { uri: "blob:http://localhost:8082/x", name: "ruhsat.pdf", mimeType: "application/pdf", file });
  expect(append).toHaveBeenCalledTimes(1);
  expect(append).toHaveBeenCalledWith("file", file, "ruhsat.pdf");
});
