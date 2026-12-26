// Backend yanıt tipleri (backend/app/api/schemas.py, driver.py). Tutarlar metin olarak gelir.

export type Currency = "EUR" | "TRY";

export interface Region {
  id: number;
  code: string;
  province: string;
  name: string;
  type: "ilce" | "havalimani";
  iata_code: string | null;
  latitude?: string;
  longitude?: string;
}

export interface VehicleType {
  id: number;
  code: string;
  name: string;
  capacity: number;
  luggage_capacity: number;
}

export type PlanCode = "standard" | "plus" | "full";

/** K-104 paket. `full`: paketler kapalıyken tek fiyat. Standart'ta `cash_amount` yolculukta şoföre ödenir. */
export interface PackageOption {
  code: PlanCode;
  total: string;
  card_amount: string;
  cash_amount: string;
  plan_fee: string;
  discount: string;
  currency: Currency;
}

/** K-98: rezervasyonun verdiği kupon (dönüş veya özür kuponu). */
export interface Coupon {
  code: string;
  kind: "return" | "apology";
  percent: number;
  valid_until: string;
  used: boolean;
}

export interface Quote {
  vehicle_type_code: string;
  is_round_trip: boolean;
  legs: { pickup_region_id: number; dropoff_region_id: number; pickup_at: string; distance_km: string; duration_minutes: number; price: string; route_polyline?: string | null }[];
  price: string;
  guarantee_fee: string;
  total: string;
  currency: Currency;
  guarantee_available: boolean;
  packages: PackageOption[];
}

export interface BookingLeg {
  id: string;
  leg_order: number;
  status: string;
  pickup_region: Region;
  dropoff_region: Region;
  pickup_address: string | null;
  dropoff_address: string | null;
  pickup_at: string;
  flight: { flight_no: string; status: string | null; estimated_at: string | null } | null;
  driver: DriverBrief | null;
  passenger_status?: string | null;
  /** K-92 maskeli arama: düğme gösterilsin mi ve hangi andan itibaren açılır. */
  call_available?: boolean;
  call_opens_at?: string | null;
  /** K-102: uçuş numarası yazılabilir; uçuş iptal olduysa yeni alış saati seçilebilir. */
  can_set_flight?: boolean;
  can_reschedule?: boolean;
  /** Ayağın rota çizgisi (Google encoded polyline). Yalnız detay ucunda dolu; listelerde null. */
  route_polyline?: string | null;
}

export interface Booking {
  id: string;
  booking_code: string;
  booking_type: "anlik" | "planli";
  status: string;
  vehicle_type: VehicleType;
  passenger_name: string;
  passenger_count: number;
  luggage_count: number;
  child_seat_count?: number;
  market_stop?: boolean;
  total_amount: string;
  /** Manuel rezervasyon: ödeme yolculukta sürücüye nakit. */
  cash_by_driver?: boolean;
  currency: Currency;
  created_at: string;
  legs: BookingLeg[];
  /** K-29: hizmet türü ve günlük kiralama koşulları (transferde null). */
  service_type?: "transfer" | "gunluk";
  daily?: DailyInfo | null;
  is_round_trip?: boolean;
  /** K-103: kişi sayısı sonradan arttıysa kimliği girilmemiş yolcu sayısı. */
  missing_passengers?: number;
  charges?: BookingCharge[];
  /** K-95, K-104: paket; kartla ödenen ve yolculukta şoföre nakit ödenecek tutar. */
  payment_plan?: PlanCode;
  card_amount?: string;
  cash_amount?: string;
  coupons?: Coupon[];
  /** K-96: rezervasyonu otel yaptıysa adı; tutar gelmez, ödeme ve iptal otelden yapılır. */
  partner_name?: string | null;
}

/** K-103: sonradan eklenen ödeme (günlük kiralamada paket aşımı, değişikliğin fiyat farkı). */
export interface BookingCharge {
  id: string;
  booking_leg_id: string;
  kind: "daily_overage" | "change_difference";
  status: "odeme_bekliyor" | "odendi" | "iade";
  amount: string;
  currency: Currency;
  extra_hours: number | null;
  extra_km: number | null;
  payable: boolean;
}

export type DailyPackage = "tam" | "yarim";

export interface DailyInfo {
  package: DailyPackage;
  days: number;
  hours_per_day: number;
  km_per_day: number;
  extra_hour_price: string;
  extra_km_price: string;
}

/** K-29 günlük kiralama teklifi (POST /daily-quotes). */
export interface DailyQuote {
  vehicle_type_code: string;
  package: DailyPackage;
  days: number;
  hours_per_day: number;
  km_per_day: number;
  day_price: string;
  price: string;
  total: string;
  currency: Currency;
  extra_hour_price: string;
  extra_km_price: string;
  schedule: { day: number; start_at: string; price: string }[];
  packages: PackageOption[];
}

export interface RefundQuote {
  refund_percent: number;
  refund_amount: string;
  guarantee_applied: boolean;
  /** K-103: gidiş-dönüşün bir yönü iptal edilince iadeden düşülen indirim. */
  discount_removed?: string;
  currency: Currency;
}

export interface Profile {
  full_name: string | null;
  email: string | null;
  phone: string | null;
  country_code: string | null;
  locale: string;
  currency: Currency;
}

export interface DriverLocation {
  lat: number;
  lng: number;
  at: string;
}

// --- Sürücü ------------------------------------------------------------------

export interface DriverMe {
  id: string;
  full_name: string;
  status: "basvuru" | "onayli" | "askida" | "pasif";
  is_online: boolean;
  missing_documents: string[];
  languages?: string[];
  has_photo?: boolean;
  /** K-81: fotoğraf onayı; onaylanana kadar yolcuya gösterilmez. */
  photo_status?: "beklemede" | "onaylandi" | "reddedildi" | null;
  photo_reject_reason?: string | null;
  rating_avg?: string | null;
  rating_count?: number;
  // K-78 sürücü detayları
  phone?: string | null;
  whatsapp_phone?: string | null;
  operating_province?: string | null;
}

/** K-97: sürücüye gösterilen, personel onaylı buluşma noktası. */
export interface MeetingPoint {
  terminal: string;
  lat: string;
  lng: string;
  label: string;
  note: string;
}

/** K-99: işin dönüşü için onay durumu. */
export interface EmptyLeg {
  available: boolean;
  opted_in: boolean;
  share_percent: number;
  home_region_id: number;
  home_region: string;
  matched_leg_id: string | null;
}

export interface Trip {
  leg_id: string;
  booking_code: string;
  status: string;
  pickup_at: string;
  pickup_region: string;
  dropoff_region: string;
  pickup_address: string | null;
  dropoff_address: string | null;
  pickup_lat: string | null;
  pickup_lng: string | null;
  passenger_name: string;
  passenger_count: number;
  luggage_count: number;
  child_seat_count?: number;
  market_stop?: boolean;
  passenger_status?: string | null;
  passenger_status_at?: string | null;
  customer_locale?: string | null;
  customer_note?: string | null;
  /** K-92 maskeli arama: yolcuyu arama düğmesi ve açılış anı. */
  call_available?: boolean;
  call_opens_at?: string | null;
  arrived_at?: string | null;
  no_show_after?: string | null;
  no_show?: boolean;
  flight_no: string | null;
  flight_status?: string | null;
  flight_estimated_at?: string | null;
  driver_amount: string;
  /** Sürücüye nakit işte yolcudan alınacak tutar (rezervasyon para biriminde). */
  cash_to_collect?: string | null;
  payment_plan?: PlanCode;
  currency: Currency;
  /** Rota çizgisi (Google encoded polyline). Tekil yolculuk, teklif kabulü ve olaylarda dolu; listelerde null. */
  route_polyline?: string | null;
  booking_type?: "anlik" | "planli";
  dropoff_lat?: string | null;
  dropoff_lng?: string | null;
  distance_km?: string | null;
  duration_minutes?: number | null;
  /** K-29: "gunluk" ise bitiş yeri serbest, süre paket saatidir. */
  service_type?: "transfer" | "gunluk";
  /** K-79: sürücünün girdiği gün sonu km. */
  day_km_used?: number | null;
  /** K-101: yolcu, arızalanan araçtan alınacak. */
  is_relay?: boolean;
  /** Açık iş bırakma isteği var. */
  release_requested?: boolean;
  /** K-99: boş dönüş işi, hakediş yarım. */
  empty_leg?: boolean;
}

export interface Offer {
  offer_id: string;
  expires_at: string;
  trip: Trip;
}

export interface DriverVehicle {
  id: string;
  plate: string;
  vehicle_type_code: string;
  brand: string;
  model: string;
  capacity: number;
  status: string;
  missing_documents: string[];
  color?: string | null;
}

export interface DriverDocument {
  id: string;
  owner_type: "driver" | "vehicle";
  owner_id: string;
  doc_type: string;
  valid_until: string | null;
  status: string;
  created_at: string;
}

export interface Earnings {
  pending_try: string;
  paid_try: string;
  entries: { id: string; net_amount: string; currency: Currency; net_amount_try: string | null; status: string; created_at: string }[];
  /** Sürücüye nakit işler: şirkete ödenecek açık tutarlar (para birimine göre). */
  owed?: Partial<Record<Currency, string>>;
  owed_entries?: { id: string; leg_id: string; collected: string; amount: string; currency: Currency; created_at: string }[];
}

// --- Adres -------------------------------------------------------------------

export interface PlaceSuggestion {
  place_id: string;
  title: string;
  subtitle: string;
}

export interface PlaceDetails {
  place_token: string;
  address: string;
  lat?: string;
  lng?: string;
  region: Region;
}

/** Rota noktası: adres aramasından (imzalı jeton) veya doğrudan havalimanı/ilçe seçimi. */
export interface Endpoint {
  label: string;
  region: Region;
  place_token?: string;
  /** Seçilen adresin tam konumu (adres aramasından); yoksa bölge merkezi kullanılır. */
  point?: { latitude: number; longitude: number };
}

// --- Uber tarzı akış (K-47..K-51) ---------------------------------------------

/** Kabul öncesi havuz işi: yolcu adı kısaltılmış, adres yok, harita uçları kırpılmış. */
export interface Job {
  leg_id: string;
  booking_code: string;
  booking_type: "anlik" | "planli";
  pickup_at: string;
  pickup_region: string;
  dropoff_region: string;
  passenger_initial: string;
  passenger_count: number;
  luggage_count: number;
  child_seat_count?: number;
  market_stop?: boolean;
  has_flight: boolean;
  flight_status?: string | null;
  flight_estimated_at?: string | null;
  vehicle_type: string;
  distance_km: string;
  duration_minutes: number | null;
  driver_amount: string;
  /** Sürücüye nakit işte yolcudan alınacak tutar (rezervasyon para biriminde). */
  cash_to_collect?: string | null;
  payment_plan?: PlanCode;
  /** K-95: nakdi ilk gün alınan günlük kiralamada günler tek tek alınamaz. */
  all_days_only?: boolean;
  currency: Currency;
  pickup_distance_km: string | null;
  offer_expires_at: string | null;
  preview_polyline: string | null;
  /** K-29: "gunluk" ise süre paket saati, mesafe km sınırıdır. */
  service_type?: "transfer" | "gunluk";
  /** K-81: günlük kiralamada kimseye atanmamış gün sayısı ve toplam kazanç ("bütün günleri kabul et"). */
  open_days?: number | null;
  open_days_amount?: string | null;
}

export interface Approach {
  target: "pickup" | "dropoff";
  target_lat: number;
  target_lng: number;
  polyline: string | null;
  distance_km: string | null;
  duration_minutes: number | null;
  finish_distance_m: number | null;
  finish_radius_m: number | null;
}

export interface ChatMessage {
  id: string;
  sender: "customer" | "driver";
  body: string;
  created_at: string;
  read_at: string | null;
  translated_body?: string | null;
  translated_lang?: string | null;
}

export interface Chat {
  open: boolean;
  unread: number;
  other_name: string;
  messages: ChatMessage[];
}

export interface TripUpdate {
  id: string;
  code: string;
  title: string;
  body: string;
  data: { type?: string; booking_code?: string; leg_id?: string };
  created_at: string;
}

export interface Eta {
  leg_id: string | null;
  status: string | null;
  eta_minutes: number | null;
  location: DriverLocation | null;
}

/** K-62 sürücü kartı. */
export interface DriverBrief {
  first_name: string;
  vehicle: string;
  plate: string;
  color?: string | null;
  languages?: string[];
  has_photo?: boolean;
}

export interface MeetingGuide {
  airport: string | null;
  airport_iata?: string | null;
  guides: MeetingGuideEntry[];
}

export interface MeetingGuideEntry {
  id: number;
  terminal: string;
  steps: { text: string; photo_path: string | null }[];
  /** K-97: yalnızca personelin onayladığı buluşma noktası. */
  point?: { lat: string; lng: string; label: string } | null;
}

export interface Rating {
  leg_id: string | null;
  rated: boolean;
  stars: number | null;
  tip_amount: string | null;
  tip_status: string | null;
  currency: Currency;
  tip_max: string;
  tip_suggestions: string[];
  /** K-75: bahşiş dahil rezervasyon toplamı. */
  total_amount: string;
  iframe_url: string | null;
}
