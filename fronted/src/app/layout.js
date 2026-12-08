import "./globals.css";

export const metadata = {
  title: "SAKSHI",
  description: "SAKSHI — Your live camera and voice navigation companion.",
  icons: {
    icon: "/sakshi-logo.jpg",
  },
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
