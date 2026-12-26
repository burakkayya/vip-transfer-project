/**
 * Karşılama tabelası (K-62, K-97): yolcu adı ve rezervasyon kodunun son dört hanesi, tam ekran ve yatay.
 * Telefon dik tutulsa bile içerik yatay çizilir; ekran yönü paketi gerekmez.
 */
import { Modal, Pressable, View, useWindowDimensions } from "react-native";
import { Logo, T, colors } from "@/components/ui";

export default function NameSign(props: { visible: boolean; onClose: () => void; name: string; code: string; flight?: string | null }) {
  const { width, height } = useWindowDimensions();
  const upright = height > width;
  const long = Math.max(width, height);
  const short = Math.min(width, height);
  const tail = props.code.replace(/[^A-Za-z0-9]/g, "").slice(-4).toUpperCase();
  return (
    <Modal visible={props.visible} animationType="fade" onRequestClose={props.onClose} supportedOrientations={["portrait", "landscape"]}>
      <Pressable accessibilityRole="button" accessibilityLabel={`Karşılama tabelası: ${props.name}, kod ${tail}. Kapatmak için dokunun.`}
        onPress={props.onClose} style={{ flex: 1, backgroundColor: "#fff", alignItems: "center", justifyContent: "center" }}>
        <View style={{ width: long, height: short, padding: 28, alignItems: "center", justifyContent: "space-between",
          transform: upright ? [{ rotate: "90deg" }] : [] }}>
          <Logo size={40} />
          <T style={{ fontSize: 92, fontWeight: "800", letterSpacing: -2, textAlign: "center", lineHeight: 100, width: long - 56 }}
            adjustsFontSizeToFit numberOfLines={2}>
            {props.name.toUpperCase()}
          </T>
          <View style={{ flexDirection: "row", gap: 24, alignItems: "baseline" }}>
            <T style={{ fontSize: 34, fontWeight: "700", letterSpacing: 4 }}>{tail}</T>
            {props.flight ? <T style={{ fontSize: 24, fontWeight: "600", color: colors.muted }}>{props.flight}</T> : null}
          </View>
        </View>
      </Pressable>
    </Modal>
  );
}
