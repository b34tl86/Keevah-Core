import qrcode from "qrcode-generator";

/**
 * The otpauth:// link as a QR code for the authenticator app. Its own chunk: AuthenticatorKey imports it with
 * React.lazy, so the library loads only when someone sets up two-step sign-in. Rendered as an <img> from a
 * data URI (allowed by the CSP), never as injected markup.
 */
export default function QrCode({ value, size = 184 }: { value: string; size?: number }) {
  const qr = qrcode(0, "M");
  qr.addData(value);
  qr.make();
  const svg = qr.createSvgTag({ cellSize: 4, margin: 4, scalable: true });
  return (
    <img
      src={`data:image/svg+xml;utf8,${encodeURIComponent(svg)}`}
      width={size}
      height={size}
      alt="QR code for your authenticator app"
      className="rounded-md border bg-white p-1"
    />
  );
}
